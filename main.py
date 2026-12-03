"""Fier: rewrite an English article in simpler English using the Gemini API."""

from __future__ import annotations

import argparse
import http.client
import json
import os
import socket
import sys
import urllib.error
import urllib.request
from typing import Mapping, TextIO

DEFAULT_LEVEL = "B1"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
API_URL_TEMPLATE = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)
REQUEST_TIMEOUT_SECONDS = 60
VALID_LEVELS = ["A2", "B1", "B2"]

STYLE_INSTRUCTION = (
    "Rewrite the following English article in simpler English for English learners. "
    "Preserve the meaning of the original article. "
    "Use short sentences and common words. "
    "Write in a slow, clear style inspired by ESLPod. "
    "Return only the rewritten text, with no commentary, headings, or explanations."
)


class FierError(Exception):
    """A predictable failure that carries a message and a process exit code."""

    def __init__(self, message: str, exit_code: int) -> None:
        super().__init__(message)
        self.message = message
        self.exit_code = exit_code


def format_error(message: str) -> str:
    """Return a single-line error string that starts with "Error: "."""
    single_line = message.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    return "Error: " + single_line


USAGE_MESSAGE = (
    "no input provided. Usage: python main.py [article.txt] "
    "[--level A2|B1|B2] [--output result.txt], or pipe text into standard input"
)


def is_blank(text: str) -> bool:
    """Return True when text is empty or contains only whitespace."""
    return text.strip() == ""


def read_text_from_file(path: str) -> str:
    """Read a file as UTF-8 text, turning read failures into FierError (exit 1)."""
    try:
        with open(path, "r", encoding="utf-8", newline="") as handle:
            return handle.read()
    except FileNotFoundError:
        raise FierError(f"{path}: file not found", 1) from None
    except IsADirectoryError:
        raise FierError(f"{path}: is a directory", 1) from None
    except PermissionError:
        raise FierError(f"{path}: permission denied", 1) from None
    except UnicodeDecodeError:
        raise FierError(f"{path}: file is not valid UTF-8 text", 1) from None
    except OSError as error:
        cause = error.strerror or str(error)
        raise FierError(f"{path}: cannot read file ({cause})", 1) from None


def read_text_from_stdin(stream: TextIO) -> str:
    """Read all of stream, or raise FierError (exit 2) if it is an interactive terminal."""
    if stream.isatty():
        raise FierError(USAGE_MESSAGE, 2)
    try:
        return stream.read()
    except UnicodeDecodeError:
        raise FierError("standard input is not valid UTF-8 text", 1) from None


def read_article(input_path: str | None, stdin: TextIO) -> str:
    """Read the article from a file or stdin and reject blank input."""
    if input_path is None:
        text = read_text_from_stdin(stdin)
    else:
        text = read_text_from_file(input_path)
    if is_blank(text):
        raise FierError("input is empty", 1)
    return text


API_KEY_VARIABLE = "GEMINI_API_KEY"


def _strip_matching_quotes(value: str) -> str:
    """Remove one layer of matching single or double quotes around value."""
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def parse_env_file(content: str) -> dict[str, str]:
    """Parse .env-style text into a dict.

    Blank lines and lines starting with "#" are skipped. An optional leading
    "export " is ignored. Each remaining line is split on the first "=", and
    one layer of matching surrounding quotes is removed from the value.
    """
    result: dict[str, str] = {}
    if content.startswith("\ufeff"):
        content = content[1:]
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if not key:
            continue
        result[key] = _strip_matching_quotes(value.strip())
    return result


def load_env_file(path: str) -> dict[str, str]:
    """Load and parse an env file. Return {} if the file does not exist."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            content = handle.read()
    except FileNotFoundError:
        return {}
    except UnicodeDecodeError:
        raise FierError(f"{path}: file is not valid UTF-8 text", 1) from None
    except OSError as error:
        cause = error.strerror or "cannot read file"
        raise FierError(f"{path}: cannot read file ({cause})", 1) from None
    return parse_env_file(content)


def load_api_key(environ: Mapping[str, str], env_file_path: str) -> str:
    """Return the Gemini API key from environ, falling back to the env file.

    Raises FierError (exit 1) if neither source has a non-empty value. The
    key value is never included in an error message.
    """
    value = environ.get(API_KEY_VARIABLE)
    if value:
        return value
    value = load_env_file(env_file_path).get(API_KEY_VARIABLE)
    if value:
        return value
    raise FierError(
        f"{API_KEY_VARIABLE} is not set. Set it as an environment variable "
        f"(export {API_KEY_VARIABLE}=your-key) or add a line "
        f"{API_KEY_VARIABLE}=your-key to a .env file in the current directory",
        1,
    )

MODEL_VARIABLE = "FIER_MODEL"


def get_model_name(environ: Mapping[str, str]) -> str:
    """Return FIER_MODEL from environ when non-empty, otherwise DEFAULT_MODEL."""
    value = environ.get(MODEL_VARIABLE)
    if value:
        return value
    return DEFAULT_MODEL


def build_prompt(article: str, level: str) -> str:
    """Build the single prompt string sent to the Gemini API.

    The prompt contains STYLE_INSTRUCTION, an instruction naming the target
    CEFR level, and the article text verbatim.
    """
    return (
        f"{STYLE_INSTRUCTION}\n\n"
        f"Target level: {level} (CEFR). "
        f"Write the simplified text so that a learner at level {level} can understand it.\n\n"
        f"Article:\n{article}"
    )


def classify_http_error(status: int, body_message: str) -> FierError:
    """Map an HTTP error status and the API's error message to a FierError (exit 1)."""
    if status in (400, 401, 403):
        return FierError(
            f"the Gemini API returned HTTP {status}: {body_message}. "
            "The API key may be invalid",
            1,
        )
    if status == 429:
        return FierError(
            f"the Gemini API rate limit or quota was exceeded (HTTP {status}): {body_message}",
            1,
        )
    if status >= 500:
        return FierError(
            f"the Gemini API service has a problem (HTTP {status}): {body_message}",
            1,
        )
    return FierError(f"the Gemini API returned HTTP {status}: {body_message}", 1)


def _redact(text: str, secret: str) -> str:
    """Remove every occurrence of secret from text."""
    if secret:
        return text.replace(secret, "[redacted]")
    return text


def _extract_api_error_message(body: bytes, reason: str) -> str:
    """Return error.message from a JSON error body, else the raw text, else reason."""
    text = body.decode("utf-8", errors="replace").strip()
    try:
        parsed = json.loads(text)
    except ValueError:
        parsed = None
    if isinstance(parsed, dict):
        error = parsed.get("error")
        if isinstance(error, dict):
            message = error.get("message")
            if isinstance(message, str) and message.strip():
                return message.strip()
    return text or reason or "no details provided"


def call_gemini(
    api_key: str,
    model: str,
    prompt: str,
    timeout: int = REQUEST_TIMEOUT_SECONDS,
) -> dict:
    """Send one generateContent request and return the parsed JSON response.

    Every failure is raised as FierError (exit 1). The API key is sent only in
    the x-goog-api-key header and never appears in any error message.
    """
    url = API_URL_TEMPLATE.format(model=model)
    payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        },
    )
    timeout_error = FierError(f"the request timed out after {timeout} seconds", 1)

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as error:
        try:
            body = error.read()
        except (OSError, http.client.HTTPException):
            body = b""
        message = _redact(_extract_api_error_message(body, error.reason or ""), api_key)
        raise classify_http_error(error.code, message) from None
    except (socket.timeout, TimeoutError):
        raise timeout_error from None
    except urllib.error.URLError as error:
        if isinstance(error.reason, (socket.timeout, TimeoutError)):
            raise timeout_error from None
        cause = _redact(str(error.reason), api_key)
        raise FierError(f"cannot reach the Gemini API ({cause})", 1) from None
    except (OSError, http.client.HTTPException) as error:
        cause = _redact(str(error) or type(error).__name__, api_key)
        raise FierError(f"cannot reach the Gemini API ({cause})", 1) from None

    unreadable = FierError("the API response was unreadable", 1)
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except ValueError:
        # Covers JSONDecodeError and UnicodeDecodeError (both ValueError subclasses).
        raise unreadable from None
    if not isinstance(parsed, dict):
        raise unreadable
    # A blocked response may omit "candidates" but carry "promptFeedback";
    # return it so extract_text can report the block reason.
    if "candidates" not in parsed and "promptFeedback" not in parsed:
        raise unreadable
    return parsed


def _block_reason(response_json: dict) -> str | None:
    """Return promptFeedback.blockReason when it is a non-empty string, else None."""
    feedback = response_json.get("promptFeedback")
    if isinstance(feedback, dict):
        reason = feedback.get("blockReason")
        if isinstance(reason, str) and reason.strip():
            return reason.strip()
    return None


def extract_text(response_json: dict) -> str:
    """Return the simplified text from a parsed Gemini response.

    Returns candidates[0].content.parts[0].text stripped of surrounding
    whitespace. Raises FierError (exit 1) if the API returned no usable text
    (including promptFeedback.blockReason in the message when present), or if
    the response lacks the expected fields entirely.
    """
    unreadable = FierError("the API response was unreadable", 1)
    if not isinstance(response_json, dict):
        raise unreadable
    if "candidates" not in response_json and "promptFeedback" not in response_json:
        raise unreadable

    candidates = response_json.get("candidates")
    first = None
    if candidates is None:
        pass
    elif isinstance(candidates, list):
        if candidates:
            first = candidates[0]
            if not isinstance(first, dict):
                raise unreadable
    else:
        raise unreadable

    text = None
    if first is not None:
        content = first.get("content")
        parts = content.get("parts") if isinstance(content, dict) else None
        if isinstance(parts, list) and parts and isinstance(parts[0], dict):
            text = parts[0].get("text")

    if isinstance(text, str) and text.strip():
        return text.strip()

    reason = _block_reason(response_json)
    if reason is not None:
        raise FierError(f"the API returned no text (block reason: {reason})", 1)
    raise FierError("the API returned no text", 1)


def _output_error(path: str, error: OSError) -> FierError:
    """Build a FierError (exit 1) naming the output path and the OSError cause."""
    cause = error.strerror or str(error) or type(error).__name__
    return FierError(f"{path}: cannot write output file ({cause})", 1)


def validate_output_path(path: str) -> None:
    """Check that path can be opened for writing, without changing existing content.

    Opens the file in append mode so existing content is not truncated. If the
    check created the file, it is removed again. Raises FierError (exit 1) with
    the path and cause on failure.
    """
    existed = os.path.lexists(path)
    try:
        with open(path, "a", encoding="utf-8"):
            pass
    except OSError as error:
        raise _output_error(path, error) from None
    if not existed:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        except OSError as error:
            raise _output_error(path, error) from None


def write_output(text: str, output_path: str | None) -> None:
    """Deliver text to stdout, or to output_path when one is given.

    Without output_path, writes text + "\\n" to stdout. With output_path, writes
    text + "\\n" to the file as UTF-8 (replacing existing content), prints a
    confirmation containing the path to stderr, and leaves stdout empty. Any
    OSError while writing becomes a FierError (exit 1).
    """
    if output_path is None:
        sys.stdout.write(text + "\n")
        return
    try:
        with open(output_path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text + "\n")
    except OSError as error:
        raise _output_error(output_path, error) from None
    sys.stderr.write(f"Saved simplified text to {output_path}\n")


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Parse command-line arguments (argv excludes the program name).

    Returns a Namespace with input_path (str | None), level (str), and output
    (str | None). argparse handles --help (usage on stdout, exit 0) and invalid
    values such as an unknown --level (message on stderr, exit 2).
    """
    parser = argparse.ArgumentParser(
        prog="main.py",
        description="Rewrite an English article in simpler English using the Gemini API.",
        epilog="If input_path is omitted, the article is read from standard input.",
    )
    parser.add_argument(
        "input_path",
        nargs="?",
        default=None,
        help="path to a UTF-8 text file containing the article "
        "(default: read from standard input)",
    )
    parser.add_argument(
        "--level",
        choices=VALID_LEVELS,
        default=DEFAULT_LEVEL,
        help="target CEFR level; valid levels: "
        + ", ".join(VALID_LEVELS)
        + f" (default: {DEFAULT_LEVEL})",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="write the simplified text to this file instead of standard output",
    )
    return parser.parse_args(argv)


ENV_FILE_NAME = ".env"


def main(argv: list[str] | None = None) -> int:
    """Run the Fier pipeline and return the process exit code.

    Every predictable failure is a FierError: its message is printed to stderr
    as a single "Error: ..." line and its exit code is returned. The output
    path check and the API key lookup both run before the Gemini call.
    """
    if argv is None:
        argv = sys.argv[1:]
    try:
        args = parse_args(argv)
        article = read_article(args.input_path, sys.stdin)
        if args.output is not None:
            validate_output_path(args.output)
        api_key = load_api_key(os.environ, ENV_FILE_NAME)
        model = get_model_name(os.environ)
        prompt = build_prompt(article, args.level)
        response = call_gemini(api_key, model, prompt)
        simplified = extract_text(response)
        write_output(simplified, args.output)
    except FierError as error:
        sys.stderr.write(format_error(error.message) + "\n")
        return error.exit_code
    return 0


if __name__ == "__main__":
    sys.exit(main())
