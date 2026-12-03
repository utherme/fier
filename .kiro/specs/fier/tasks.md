# Implementation Plan: Fier CLI Simplifier

## Overview

Implement Fier as a single-file Python 3.9+ CLI in `/Users/wu/python/fier/main.py`, using only the standard library. The plan builds the file bottom-up: shared constants and error handling first, then input and config, the Gemini client, output delivery, and finally argument parsing and the `main()` orchestration that wires everything together. Every function is a module-level function, with no I/O at import time. The existing placeholder `main()` in `main.py` is replaced.

## Tasks

- [x] 1. Set up the main.py skeleton, constants, and error handling
  - Replace the placeholder contents of `main.py` with a module that has the needed standard library imports (`argparse`, `json`, `os`, `socket`, `sys`, `urllib.request`, `urllib.error`, `typing`) and `from __future__ import annotations` so the type hints work on Python 3.9
  - Define constants: `DEFAULT_LEVEL = "B1"`, `DEFAULT_MODEL = "gemini-2.5-flash"`, `API_URL_TEMPLATE`, `REQUEST_TIMEOUT_SECONDS = 60`, `VALID_LEVELS = ["A2", "B1", "B2"]`, and the `STYLE_INSTRUCTION` text
  - `STYLE_INSTRUCTION` must tell the model to preserve meaning, use short sentences and common words, write in a slow, clear ESLPod-inspired style, and return only the rewritten text with no commentary, headings, or explanations
  - Implement `class FierError(Exception)` with `message` and `exit_code` attributes
  - Implement `format_error(message)`, which collapses newlines into spaces and prefixes `"Error: "`
  - _Requirements: 5.2, 5.3, 5.5, 6.7, 8.1, 8.2_

- [x] 2. Implement input reading and configuration loading
  - [x] 2.1 Implement the Input_Reader functions
    - `is_blank(text)` returns `True` iff `text.strip() == ""`
    - `read_text_from_file(path)` reads the file as UTF-8. It turns `FileNotFoundError` into a `FierError` (exit 1) whose message contains the path and "file not found". It turns `IsADirectoryError`, `PermissionError`, and `UnicodeDecodeError` into a `FierError` (exit 1) whose message contains the path and the cause
    - `read_text_from_stdin(stream)` raises a `FierError` (exit 2) with a usage message if `stream.isatty()` is true. Otherwise it returns `stream.read()`
    - `read_article(input_path, stdin)` dispatches to the file or stdin reader and raises a `FierError` (exit 1) stating the input is empty when `is_blank(text)` is true
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 2.1, 2.2, 2.3_

  - [x] 2.2 Implement the Config_Loader functions
    - `parse_env_file(content)` is a pure function. It skips blank lines and `#` comment lines, strips an optional leading `export `, splits on the first `=`, and removes one layer of matching single or double quotes from the value
    - `load_env_file(path)` returns `{}` when the file does not exist, with no error. Otherwise it reads the file as UTF-8 and delegates to `parse_env_file`
    - `load_api_key(environ, env_file_path)` prefers a non-empty `GEMINI_API_KEY` from `environ`, then falls back to the env file. If neither has a non-empty value, it raises a `FierError` (exit 1) that names `GEMINI_API_KEY` and explains how to set it in the environment or a `.env` file
    - Make sure the API key value is never included in any error message
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 8.6_

- [x] 3. Checkpoint - Ensure the module imports cleanly
  - Ensure `main.py` imports without errors or output, ask the user if questions arise.

- [x] 4. Implement the Simplifier (prompt, Gemini call, response extraction)
  - [x] 4.1 Implement model selection and prompt construction
    - `get_model_name(environ)` returns a non-empty `FIER_MODEL` from `environ`, otherwise `DEFAULT_MODEL`
    - `build_prompt(article, level)` is a pure function that returns one string containing `STYLE_INSTRUCTION`, an instruction naming the target level, and the article text verbatim
    - _Requirements: 3.1, 3.2, 5.1, 5.2, 5.3, 5.5, 5.6, 8.6_

  - [x] 4.2 Implement HTTP error classification and the Gemini call
    - `classify_http_error(status, body_message)` returns a `FierError` (exit 1). For 400, 401, and 403, the message contains the status code, the body message, and a note that the API key may be invalid. For 429, it states the rate limit or quota was exceeded. For 500 and above, it contains the status code and states the service has a problem
    - `call_gemini(api_key, model, prompt, timeout=REQUEST_TIMEOUT_SECONDS)` sends one `POST` through `urllib.request` to `API_URL_TEMPLATE` with the `x-goog-api-key` and `Content-Type: application/json` headers and the body `{"contents": [{"parts": [{"text": prompt}]}]}`
    - On `urllib.error.HTTPError`, read the response body, extract the API's error message when the body is JSON (falling back to the raw text), and raise the result of `classify_http_error`
    - On `socket.timeout` or `TimeoutError`, including one wrapped in `URLError.reason`, raise a `FierError` stating the request timed out. On other `URLError`, raise a `FierError` containing the failure cause
    - If the success body is not valid JSON, or it is JSON without the expected `candidates` field, raise a `FierError` (exit 1) stating the API response was unreadable
    - Never include the API key in any message
    - _Requirements: 4.7, 5.1, 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 8.3_

  - [x] 4.3 Implement response text extraction
    - `extract_text(response_json)` returns `candidates[0].content.parts[0].text` stripped of surrounding whitespace when it is present and non-empty
    - If `candidates` is empty or missing, or the first candidate has no usable text, raise a `FierError` (exit 1) stating the API returned no text and including `promptFeedback.blockReason` when present
    - If the JSON lacks the expected fields entirely, raise a `FierError` stating the API response was unreadable
    - _Requirements: 5.4, 5.7, 6.6, 8.6_

- [x] 5. Implement the Output_Writer
  - [x] 5.1 Implement output validation and delivery
    - `validate_output_path(path)` checks that the file can be opened for writing without truncating existing content, using append mode and removing the file again if the check created it. It raises a `FierError` (exit 1) with the path and cause on failure
    - `write_output(text, output_path)` prints `text + "\n"` to stdout when `output_path` is `None`. Otherwise it writes `text + "\n"` to the file as UTF-8, replacing existing content, prints a confirmation containing the path to stderr, and leaves stdout empty
    - Turn any `OSError` while writing into a `FierError` (exit 1) with the path and cause
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.6_

- [x] 6. Implement the CLI parser and wire everything together in main()
  - [x] 6.1 Implement `parse_args`
    - Use `argparse` with an optional positional `input_path` (`nargs="?"`), `--level` with `choices=VALID_LEVELS` and `default=DEFAULT_LEVEL`, and `--output`
    - Let `argparse` handle `--help` (exit 0, usage to stdout) and invalid values (message to stderr, exit 2). The help text must list the options and the valid levels
    - _Requirements: 3.1, 3.2, 3.3, 3.4_

  - [x] 6.2 Implement `main()` and the script entry point
    - `main(argv=None) -> int` runs these steps in order inside one `try/except FierError`: `parse_args`, `read_article`, `validate_output_path` (only when `--output` is given), `load_api_key` (with `.env` in the current working directory), `get_model_name`, `build_prompt`, `call_gemini`, `extract_text`, `write_output`
    - On `FierError`, print `format_error(error.message)` to stderr and return `error.exit_code`. On success, return `0`
    - Make sure the output path validation and the API key lookup both happen before `call_gemini`
    - Add `if __name__ == "__main__": sys.exit(main())` and make sure no I/O happens at import time
    - _Requirements: 4.5, 4.7, 6.7, 7.5, 7.6, 8.4, 8.5_

- [x] 7. Final checkpoint - Ensure the CLI runs
  - Ensure `python main.py --help` works and that `main.py` imports without side effects, ask the user if questions arise.

## Notes

- All code goes in `main.py` and uses only the Python standard library.
- Each task references specific requirements for traceability.
- Checkpoints ensure incremental validation.
- Tests are intentionally left out of this plan at the user's request.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2.1"] },
    { "id": 2, "tasks": ["2.2"] },
    { "id": 3, "tasks": ["3"] },
    { "id": 4, "tasks": ["4.1"] },
    { "id": 5, "tasks": ["4.2"] },
    { "id": 6, "tasks": ["4.3"] },
    { "id": 7, "tasks": ["5.1"] },
    { "id": 8, "tasks": ["6.1"] },
    { "id": 9, "tasks": ["6.2"] },
    { "id": 10, "tasks": ["7"] }
  ]
}
```
