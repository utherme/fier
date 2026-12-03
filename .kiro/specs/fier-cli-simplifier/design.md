# Design Document

## Overview

Fier is a single-file Python 3.9+ command-line tool. It reads an English article from a file or standard input, builds a prompt that asks the Gemini API to rewrite the article in simpler English at a target CEFR level, sends the request over HTTPS using only the Python standard library, and delivers the simplified result to standard output or to a file.

The design keeps `main.py` organized as a small set of pure, independently testable functions (argument parsing, env-file parsing, prompt construction, response extraction, HTTP error classification, output formatting) wired together by a thin `main()` orchestration function. Pure functions carry the input-validation and data-transformation logic; the orchestration function carries all I/O (file access, network access, process exit).

This separation exists because the requirements (8.6) explicitly require that env-file parsing, prompt construction, and response extraction be callable by tests without network access, and because it lets the design apply property-based testing to the parts of the program that are pure functions over a wide input space, while using example-based and mocked tests for the I/O-bound parts.

Research notes (Gemini REST API):
- The Gemini REST endpoint for one-shot generation is `POST https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent`, authenticated with the API key either as a `?key=` query parameter or an `x-goog-api-key` header, with a JSON body shaped as `{"contents": [{"parts": [{"text": "..."}]}]}` and a `systemInstruction` field for style/behavior guidance ([Gemini API reference](https://ai.google.dev/api/generate-content), [Gemini API docs](https://ai.google.dev/gemini-api/docs)).
- A successful response has the shape `{"candidates": [{"content": {"parts": [{"text": "..."}]}, "finishReason": "..."}], "promptFeedback": {...}}`; when content is blocked, `candidates` can be empty or missing and `promptFeedback.blockReason` explains why (observed in community examples such as the [curl example in this gist](https://gist.github.com/jph00/911374e801f4a85577fddc8bbb2a2ac3) and the official API reference above). Fier's response-extraction logic is designed defensively around both the normal-text shape and the blocked/empty shape.
- This design uses `x-goog-api-key` as an HTTP header rather than a `?key=` query parameter so the API key never appears in a URL that might be logged. The design uses a single named constant for the default model (Requirement 5.5) and reads `FIER_MODEL` to override it (Requirement 5.6).

## Architecture

Fier runs as a single process with one linear pipeline. Each stage is implemented by one or more pure functions; `main()` sequences the stages and handles all error translation to exit codes.

```mermaid
flowchart TD
    A[main argv] --> B[parse_args]
    B -->|level, output, input_path| C[read_article]
    C -->|article text| D{output path given?}
    D -->|yes| E[validate_output_path]
    D -->|no| F[load_api_key]
    E --> F
    F -->|api_key| G[get_model_name]
    G --> H[build_prompt]
    H -->|prompt| I[call_gemini]
    I -->|raw JSON| J[extract_text]
    J -->|simplified text| K[write_output]
    K --> L[exit 0]

    B -.error.-> X[FierError]
    C -.error.-> X
    E -.error.-> X
    F -.error.-> X
    I -.error.-> X
    J -.error.-> X
    K -.error.-> X
    X --> Y[format_error + print to stderr]
    Y --> Z[exit with Exit_Code]
```

Key architectural decisions:

- **Validate before calling the network.** `validate_output_path` and `load_api_key` both run before `call_gemini`, satisfying Requirements 4.5 and 7.6 (fail fast, never waste an API call on a request that cannot be fulfilled or delivered).
- **One exception type carries the exit code.** All predictable failures raise `FierError(message, exit_code)`. `main()` has one `try/except FierError` block that prints `format_error(message)` to stderr and returns `exit_code`. This keeps Requirement 6.7 (no traceback, single line, starts with `Error:`) centralized in one place instead of repeated at every call site.
- **No module-level side effects.** All file reads, network calls, and `print()` calls happen inside functions invoked from `main()`, never at import time, satisfying Requirement 8.5.

## Components and Interfaces

All components live in `main.py` as module-level functions. There are no classes; the CLI is small enough that plain functions plus one exception type are sufficient and keep the file easy to read top to bottom.

### CLI_Parser

```python
def parse_args(argv: list[str]) -> argparse.Namespace
```
- Uses `argparse` with a single optional positional `input_path`, `--level` (`choices=["A2", "B1", "B2"]`, `default=DEFAULT_LEVEL`), and `--output`.
- `argparse`'s own `choices` validation satisfies Requirement 3.3 (invalid `--level` prints to stderr and exits 2) and its built-in `--help` handling satisfies Requirement 3.4 (exit 0, usage to stdout) without custom code.

### Input_Reader

```python
def is_blank(text: str) -> bool
def read_text_from_file(path: str) -> str
def read_text_from_stdin(stream: TextIO) -> str
def read_article(input_path: str | None, stdin: TextIO) -> str
```
- `is_blank` returns `True` iff `text.strip() == ""`. Shared by both the file and stdin paths (Requirements 1.4, 2.3).
- `read_text_from_file` opens the file as UTF-8 text; translates `FileNotFoundError`, `IsADirectoryError`, `PermissionError`, and `UnicodeDecodeError` into `FierError` with Exit_Code 1 and a message containing the path and the cause (Requirements 1.2, 1.3).
- `read_text_from_stdin` checks `stream.isatty()` first; if interactive, raises `FierError` with Exit_Code 2 (Requirement 2.2); otherwise reads `stream.read()` fully.
- `read_article` dispatches to one of the two readers based on whether `input_path` is `None`, then raises `FierError` (Exit_Code 1) if `is_blank(text)` (Requirements 1.4, 2.3).

### Config_Loader

```python
def parse_env_file(content: str) -> dict[str, str]
def load_env_file(path: str) -> dict[str, str]
def load_api_key(environ: Mapping[str, str], env_file_path: str) -> str
```
- `parse_env_file` is a pure function: splits `content` into lines, skips blank lines and lines whose first non-whitespace character is `#`, strips an optional leading `export ` keyword, splits each remaining line on the first `=`, and strips one layer of matching surrounding single or double quotes from the value (Requirement 4.4).
- `load_env_file` returns `{}` if the file does not exist (Requirement 4.6), otherwise reads it as UTF-8 text and delegates to `parse_env_file`.
- `load_api_key` checks `environ.get("GEMINI_API_KEY")` first (non-empty wins, Requirements 4.1, 4.3), falls back to the parsed env file's `GEMINI_API_KEY` (Requirement 4.2), and raises `FierError` with Exit_Code 1 naming `GEMINI_API_KEY` if neither is a non-empty value (Requirement 4.5).

### Simplifier

```python
STYLE_INSTRUCTION: str
DEFAULT_MODEL: str = "gemini-2.5-flash"
DEFAULT_LEVEL: str = "B1"

def get_model_name(environ: Mapping[str, str]) -> str
def build_prompt(article: str, level: str) -> str
def call_gemini(api_key: str, model: str, prompt: str, timeout: int = 60) -> dict
def extract_text(response_json: dict) -> str
```
- `get_model_name` returns `environ["FIER_MODEL"]` if set and non-empty, else `DEFAULT_MODEL` (Requirements 5.5, 5.6).
- `build_prompt` is a pure function that concatenates `STYLE_INSTRUCTION`, an instruction naming the target `level`, and the `article`, returning one string used as the request's text part (Requirements 3.1, 5.1, 5.2, 5.3). `STYLE_INSTRUCTION` is a module constant whose fixed wording directs the model to preserve meaning, use short sentences and common words, write in a slow/clear ESLPod-inspired style, and return only the rewritten text with no commentary.
- `call_gemini` issues one `POST` to `https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent` using `urllib.request`, with the API key in the `x-goog-api-key` header and `{"contents": [{"parts": [{"text": prompt}]}]}` as the JSON body, with `timeout=60` (Requirements 5.1, 6.5, 8.3). It catches `urllib.error.HTTPError` (passing `code` and response body to the HTTP error classifier below), `urllib.error.URLError`/`socket.timeout` (network/timeout errors), and returns the parsed JSON body on success.
- `extract_text` is a pure function of the parsed response JSON: if `candidates[0].content.parts[0].text` is present and non-empty, returns it stripped of leading/trailing whitespace (Requirement 5.4); otherwise raises `FierError` with Exit_Code 1, including `promptFeedback.blockReason` in the message when present (Requirement 5.7), or stating the response was unreadable when the JSON lacks the expected fields entirely (Requirement 6.6).

### HTTP error classification

```python
def classify_http_error(status: int, body_message: str) -> FierError
```
- Pure function mapping an HTTP status code and the API's error message to a `FierError` with Exit_Code 1:
  - 400/401/403 → message contains the status code, `body_message`, and a note that the API key may be invalid (Requirement 6.1).
  - 429 → message states the rate limit or quota was exceeded (Requirement 6.2).
  - ≥500 → message contains the status code and states the service has a problem (Requirement 6.3).
- Network failures (`URLError` not wrapping an HTTP response) and timeouts are translated directly in `call_gemini` into `FierError` messages describing the cause (Requirement 6.4) or stating the request timed out (Requirement 6.5), without going through `classify_http_error`, since there is no status code.

### Output_Writer

```python
def validate_output_path(path: str) -> None
def write_output(text: str, output_path: str | None) -> None
```
- `validate_output_path` checks the target file can be opened for writing (parent directory exists and is writable) without truncating any existing content, raising `FierError` with Exit_Code 1 on failure (Requirement 7.4). Called before `call_gemini` whenever `--output` is supplied (Requirement 7.6).
- `write_output` writes `text + "\n"` to stdout (Requirement 7.1) when `output_path` is `None`; otherwise writes `text + "\n"` as UTF-8 to the file, replacing its contents, and prints a confirmation containing the path to stderr while leaving stdout empty (Requirements 7.2, 7.3).

### Error handling and orchestration

```python
class FierError(Exception):
    def __init__(self, message: str, exit_code: int): ...

def format_error(message: str) -> str
def main(argv: list[str] | None = None) -> int
```
- `format_error` collapses any embedded newlines in `message` into spaces and prepends `"Error: "`, guaranteeing a single line (Requirement 6.7).
- `main` calls `parse_args`, `read_article`, `validate_output_path` (if `--output`), `load_api_key`, `get_model_name`, `build_prompt`, `call_gemini`, `extract_text`, `write_output` in order inside one `try` block, catching `FierError` and printing `format_error(error.message)` to stderr, returning `error.exit_code`. On success it returns `0` (Requirement 7.5). The script entry point is `if __name__ == "__main__": sys.exit(main())` (Requirement 8.4), so importing the module performs no I/O (Requirement 8.5).

## Data Models

Fier has no persistent data store; its "models" are the in-memory shapes passed between functions.

```python
# CLI arguments (argparse.Namespace with these attributes)
input_path: str | None      # positional argument; None means "read stdin"
level: str                  # one of "A2", "B1", "B2"; default DEFAULT_LEVEL
output: str | None          # path to write result; None means "print to stdout"

# Parsed .env file
EnvMap = dict[str, str]     # e.g. {"GEMINI_API_KEY": "abc123"}

# Gemini request body (sent as JSON)
{
    "contents": [
        {"parts": [{"text": str}]}   # the fully-built prompt
    ]
}

# Gemini response body (received as JSON), success shape
{
    "candidates": [
        {
            "content": {"parts": [{"text": str}]},
            "finishReason": str
        }
    ],
    "promptFeedback": {"blockReason": str}   # optional
}

# Gemini response body, blocked/empty shape
{
    "candidates": [],                         # or omitted entirely
    "promptFeedback": {"blockReason": str}    # e.g. "SAFETY"
}

# Internal error carrier
FierError(message: str, exit_code: int)       # exit_code is 1 or 2
```

Constants:
- `DEFAULT_LEVEL = "B1"`
- `DEFAULT_MODEL` — single named constant holding the Gemini model name (Requirement 5.5), overridable by the `FIER_MODEL` environment variable (Requirement 5.6).
- `API_URL_TEMPLATE = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"`
- `REQUEST_TIMEOUT_SECONDS = 60`
- `STYLE_INSTRUCTION` — fixed prompt text (Requirements 5.2, 5.3).

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

Property-based testing applies to Fier's pure functions (env-file parsing, prompt construction, response extraction, HTTP error classification, blank detection, error formatting, and the file/stdin round trips), which together cover the bulk of the program's testable logic. The remaining requirements are single fixed scenarios (e.g. `--help` output, default-level selection, which stream receives which output) or structural requirements about file layout and dependencies; these are covered in the Testing Strategy as unit/integration tests rather than properties.

### Property 1: Blank detection is exactly whitespace-or-empty

*For any* string composed entirely of whitespace characters (including the empty string), `is_blank` returns `True`; for any string that contains at least one non-whitespace character, `is_blank` returns `False`.

**Validates: Requirements 1.4, 2.3**

### Property 2: Reading an article is a round trip

*For any* non-blank UTF-8 string written as the content of a file, `read_text_from_file` of that file's path returns exactly that string; for any non-blank UTF-8 string fed into an in-memory stream, `read_text_from_stdin` of that stream returns exactly that string.

**Validates: Requirements 1.1, 2.1**

### Property 3: Invalid level values are rejected before any network call

*For any* string that is not exactly `"A2"`, `"B1"`, or `"B2"`, calling `parse_args` with that string as `--level` raises a parser error and causes the process to exit with Exit_Code 2, without `call_gemini` ever being invoked.

**Validates: Requirements 3.3**

### Property 4: Env file parsing is a round trip

*For any* dictionary mapping valid environment-variable-style keys to string values containing no newline characters, formatting that dictionary into `.env` syntax (one `KEY=value` line per entry, optionally prefixing some lines with `export `, optionally wrapping some values in matching single or double quotes, and interleaving blank lines and `#`-comment lines between entries) and then calling `parse_env_file` on the resulting text returns a dictionary equal to the original.

**Validates: Requirements 4.4**

### Property 5: Environment value takes precedence over env-file value

*For any* two distinct non-empty strings, if the first is set as `GEMINI_API_KEY` in the process environment and the second is set as `GEMINI_API_KEY` in the env file, `load_api_key` returns the first (environment) value.

**Validates: Requirements 4.1, 4.2, 4.3**

### Property 6: Prompt construction includes the article, the level, and the style instruction

*For any* non-blank article text and any valid level, `build_prompt(article, level)` returns a string that contains the article text verbatim, contains the level string, and contains the full `STYLE_INSTRUCTION` text.

**Validates: Requirements 3.1, 5.1, 5.2, 5.3**

### Property 7: Model name resolution favors a non-empty override

*For any* non-empty string, if `FIER_MODEL` is set to that string in the environment, `get_model_name` returns that exact string; if `FIER_MODEL` is unset or set to an empty string, `get_model_name` returns `DEFAULT_MODEL`.

**Validates: Requirements 5.6**

### Property 8: Successful extraction strips surrounding whitespace and nothing else

*For any* core string and any combination of leading/trailing whitespace padding, wrapping the padded string as `candidates[0].content.parts[0].text` in an otherwise well-formed response object and calling `extract_text` on it returns exactly the unpadded core string.

**Validates: Requirements 5.4**

### Property 9: Missing or blocked text always raises an error, surfacing the block reason when present

*For any* response object whose `candidates` list is empty or omitted, or whose first candidate has no usable text, `extract_text` raises a `FierError`; whenever such a response additionally includes `promptFeedback.blockReason` set to some string, that string appears in the raised error's message.

**Validates: Requirements 5.7**

### Property 10: Malformed response bodies are reported as unreadable

*For any* string that is not valid JSON, and for any valid JSON object that lacks a `candidates` field entirely, parsing that body raises a `FierError` whose message states the API response was unreadable.

**Validates: Requirements 6.6**

### Property 11: HTTP status codes classify into the correct error bucket

*For any* HTTP status code in `{400, 401, 403}` and any body message string, `classify_http_error` returns a `FierError` with Exit_Code 1 whose message contains the status code, the body message, and a note that the API key may be invalid. *For any* status code equal to `429`, the returned message states the rate limit or quota was exceeded. *For any* status code of `500` or greater, the returned message contains the status code and states the service has a problem. In all three cases the error's exit code is 1.

**Validates: Requirements 6.1, 6.2, 6.3**

### Property 12: Formatted errors are always a single line starting with "Error:"

*For any* string, including strings containing embedded newline characters, `format_error` of that string starts with `"Error: "` and contains no newline character.

**Validates: Requirements 6.7**

### Property 13: Writing output to a file is a round trip, regardless of prior content

*For any* string and any pre-existing file content, calling `write_output(text, path)` and then reading `path` back as UTF-8 text yields exactly `text + "\n"`, regardless of what the file contained beforehand.

**Validates: Requirements 7.2**

### Property reflection

- Properties 1 and 2 stay separate: Property 1 tests a predicate (`is_blank`) used by both the file and stdin paths, while Property 2 tests that the readers preserve content; neither implies the other.
- Requirements 3.1, 5.1, 5.2, and 5.3 were merged into Property 6, since all four describe what the single `build_prompt` function must include in its output — testing them as separate properties would re-run the same function with the same kind of assertion.
- Requirements 6.1, 6.2, and 6.3 were merged into Property 11, since they are three branches of the same pure classifier function (`classify_http_error`) distinguished only by which status code range is generated.
- Requirement 4.3 (env wins over file) was generalized into Property 5 rather than kept as a fixed example, since the same round-trip-style reasoning used for Property 4 extends naturally to a two-source precedence check.
- Property 9 subsumes what would otherwise be two separate properties ("empty candidates raises" and "block reason is surfaced"), since both describe the same function's behavior on the same class of malformed/blocked inputs.

## Error Handling

All predictable failures are represented by one exception, `FierError(message: str, exit_code: int)`, raised by the component that detects the problem and caught once in `main()`:

| Source | Condition | Exit_Code |
|---|---|---|
| `parse_args` (via `argparse`) | invalid `--level`, unknown argument | 2 |
| `read_article` | stdin is a tty with no file argument | 2 |
| `read_article` | file not found, unreadable, not UTF-8, or blank/empty (file or stdin) | 1 |
| `validate_output_path` | output path not writable | 1 |
| `load_api_key` | no API key in environment or env file | 1 |
| `call_gemini` / `classify_http_error` | HTTP 4xx/429/5xx, network failure, timeout | 1 |
| `extract_text` | no usable text, blocked response, or unreadable/invalid JSON body | 1 |
| `write_output` | output file cannot be written | 1 |

`main()` wraps the entire pipeline in one `try/except FierError`, prints `format_error(error.message)` to stderr, and returns `error.exit_code`. No other exception type is expected to escape to `main()`; any unexpected exception is allowed to propagate as a last resort during development but is not part of the documented contract (the requirements only govern the predictable error conditions above). `--help` and argument-parsing errors are handled by `argparse` itself, which already prints to the correct stream and calls `sys.exit` with 0 or 2 as required (3.3, 3.4), so `main()` does not need to intercept `SystemExit` from argument parsing.

## Testing Strategy

**Property tests** (Python, using the `hypothesis` library, minimum 100 examples per test, each tagged with a comment referencing its design property):

- One `@given`-decorated test per property in the Correctness Properties section above (13 tests), each tagged `# Feature: fier-cli-simplifier, Property N: <property text>`.
- Network and file-system boundaries are mocked or use `tmp_path` fixtures so that property tests never make real HTTP calls (Properties 2, 13 use `tmp_path`; Properties 6-11 operate purely in memory; Property 3 invokes `parse_args` only, which never reaches `call_gemini`).

**Unit/example tests** (using `unittest` or `pytest`, standard library `unittest.mock` for mocking `urllib.request.urlopen`):

- Default level used when `--level` omitted (3.2).
- `--help` prints usage, options, and valid levels to stdout and exits 0 (3.4).
- File-read edge cases: permission error, directory path, invalid UTF-8 (1.3).
- File-not-found message contains path and "file not found", exits 1 (1.2).
- Interactive stdin with no file argument prints usage to stderr, exits 2 (2.2).
- API key precedence examples: env only, env-file only, file missing (4.1, 4.2, 4.6).
- Missing API key error names `GEMINI_API_KEY` and exits 1 before any network call (4.5).
- API key value never appears in captured stdout, stderr, or an output file across a run where the Gemini call is mocked to fail (4.7).
- Network failure and timeout exceptions from `urlopen` are each translated into the expected message and Exit_Code 1 (6.4, 6.5).
- Successful run with no `--output` prints result plus newline to stdout and nothing else (7.1).
- Successful run with `--output` writes the file, prints a confirmation containing the path to stderr, and leaves stdout empty (7.3).
- Unwritable `--output` path causes exit 1 and the mocked Gemini call is never invoked (7.4, 7.6).
- Successful end-to-end run (mocked API) exits 0 (7.5).
- Importing `main` as a module performs no I/O (`unittest.mock.patch` asserting no calls) (8.5).
- `python -m main` / `if __name__ == "__main__"` wiring calls `main()` and uses its return value as the process exit code (8.4).

This split keeps iteration-heavy randomized testing on the cheap, pure functions (prompt building, parsing, classification, formatting) and keeps the network- and filesystem-touching behavior on small, fast, mock-based example tests, consistent with the cost/value guidance for property-based testing.
