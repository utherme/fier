# Requirements Document

## Introduction

Fier is a single-file Python command-line tool (entry point `main.py`) that rewrites an English article in simpler English for English learners. The output uses a slow, clear style inspired by ESLPod: short sentences, common words, and the same meaning as the original. Fier sends the article text to the Gemini API, which produces the simplified text. Fier prints the result to the terminal or saves it to a file.

Usage: `python main.py [article.txt] [--level A2|B1|B2] [--output result.txt]`

Fier is implemented with native Python and minimal third-party dependencies, and all application code lives in `main.py`.

## Glossary

- **Fier**: The command-line application implemented in `main.py`.
- **CLI_Parser**: The component of Fier that reads and validates command-line arguments.
- **Input_Reader**: The component of Fier that obtains the article text from a file or from standard input.
- **Config_Loader**: The component of Fier that obtains the Gemini API key from the process environment or from a `.env` file.
- **Simplifier**: The component of Fier that builds the prompt, calls the Gemini API, and returns the simplified text.
- **Output_Writer**: The component of Fier that delivers the simplified text to the terminal or to a file.
- **Article**: The English source text that the user wants to simplify.
- **Simplified_Text**: The English text returned by Fier after simplification.
- **Level**: A target CEFR proficiency level for the Simplified_Text. The valid values are `A2`, `B1`, and `B2`.
- **Default_Level**: The Level that Fier uses when the user does not supply `--level`. The Default_Level is `B1`.
- **Gemini_API**: The Google Gemini generative language HTTP API that Fier calls to perform simplification.
- **API_Key**: The credential that authenticates Fier to the Gemini_API.
- **API_Key_Variable**: The environment variable named `GEMINI_API_KEY`, which holds the API_Key.
- **Env_File**: A file named `.env` in the current working directory, containing `NAME=value` lines.
- **Style_Instruction**: The portion of the prompt that tells the Gemini_API to write in a slow, clear ESLPod-inspired style.
- **Exit_Code**: The integer status that Fier returns to the shell when the process ends.

## Requirements

### Requirement 1: Accept Article Input from a File

**User Story:** As an English learner, I want to pass an article file on the command line, so that I can simplify text I have saved on disk.

#### Acceptance Criteria

1. WHEN the user supplies a file path as a positional argument, THE Input_Reader SHALL read the file contents as UTF-8 text and pass the contents to the Simplifier.
2. IF the file path supplied by the user does not exist, THEN THE Fier SHALL print an error message that contains the file path and the phrase "file not found" to standard error, and SHALL exit with Exit_Code 1.
3. IF the file path supplied by the user cannot be read because of a permission error, a directory path, or invalid UTF-8 content, THEN THE Fier SHALL print an error message that contains the file path and the cause to standard error, and SHALL exit with Exit_Code 1.
4. IF the file supplied by the user contains only whitespace or no characters, THEN THE Fier SHALL print an error message stating that the input is empty to standard error, and SHALL exit with Exit_Code 1.

### Requirement 2: Accept Article Input from Standard Input

**User Story:** As a command-line user, I want to pipe text into Fier, so that I can combine Fier with other tools.

#### Acceptance Criteria

1. WHEN the user supplies no file path, THE Input_Reader SHALL read all of standard input as UTF-8 text until end of input and pass the text to the Simplifier.
2. IF no file path is supplied and standard input is an interactive terminal, THEN THE Fier SHALL print a usage message to standard error and SHALL exit with Exit_Code 2.
3. IF the text read from standard input contains only whitespace or no characters, THEN THE Fier SHALL print an error message stating that the input is empty to standard error, and SHALL exit with Exit_Code 1.

### Requirement 3: Select the Target Level

**User Story:** As an English learner, I want to choose a target proficiency level, so that the simplified text matches my ability.

#### Acceptance Criteria

1. WHEN the user supplies `--level` with the value `A2`, `B1`, or `B2`, THE Simplifier SHALL include that Level in the prompt sent to the Gemini_API.
2. WHEN the user does not supply `--level`, THE Simplifier SHALL use the Default_Level in the prompt sent to the Gemini_API.
3. IF the user supplies a `--level` value other than `A2`, `B1`, or `B2`, THEN THE CLI_Parser SHALL print an error message that lists the valid Level values to standard error, and SHALL exit with Exit_Code 2 before any call to the Gemini_API.
4. WHEN the user supplies `--help`, THE CLI_Parser SHALL print the usage, the options `--level` and `--output`, and the valid Level values to standard output, and SHALL exit with Exit_Code 0.

### Requirement 4: Load the API Key

**User Story:** As a user, I want Fier to read my Gemini API key from the environment or a `.env` file, so that I do not have to type the key on every run.

#### Acceptance Criteria

1. WHEN the API_Key_Variable is set to a non-empty value in the process environment, THE Config_Loader SHALL use that value as the API_Key.
2. WHEN the API_Key_Variable is not set in the process environment and the Env_File defines `GEMINI_API_KEY` with a non-empty value, THE Config_Loader SHALL use the Env_File value as the API_Key.
3. WHEN the API_Key_Variable is set in both the process environment and the Env_File, THE Config_Loader SHALL use the process environment value as the API_Key.
4. WHEN THE Config_Loader reads the Env_File, THE Config_Loader SHALL ignore blank lines and lines that begin with `#`, SHALL remove surrounding single or double quotes from values, and SHALL ignore an optional leading `export ` keyword on a line.
5. IF neither the process environment nor the Env_File provides a non-empty API_Key, THEN THE Fier SHALL print an error message that names `GEMINI_API_KEY` and explains how to set it in the environment or in a `.env` file to standard error, and SHALL exit with Exit_Code 1 before any call to the Gemini_API.
6. IF the Env_File does not exist, THEN THE Config_Loader SHALL continue by using the process environment only, without printing an error.
7. THE Fier SHALL exclude the API_Key from all terminal output, error messages, and output files.

### Requirement 5: Simplify the Article with the Gemini API

**User Story:** As an English learner, I want my article rewritten in simpler English, so that I can read and understand it more easily.

#### Acceptance Criteria

1. WHEN the Simplifier receives an Article and a Level, THE Simplifier SHALL send one request to the Gemini_API over HTTPS that contains the Style_Instruction, the Level, and the Article.
2. THE Style_Instruction SHALL direct the Gemini_API to preserve the meaning of the Article, to use short sentences, to use common words, and to write in a slow, clear style inspired by ESLPod.
3. THE Style_Instruction SHALL direct the Gemini_API to return only the Simplified_Text, without commentary, headings, or explanations added by the Gemini_API.
4. WHEN the Gemini_API returns a successful response that contains text, THE Simplifier SHALL return that text with leading and trailing whitespace removed as the Simplified_Text.
5. THE Simplifier SHALL use a Gemini model name defined in one named constant in `main.py`.
6. WHERE the environment variable `FIER_MODEL` is set to a non-empty value, THE Simplifier SHALL use that value as the Gemini model name instead of the named constant.
7. IF the Gemini_API returns a successful response that contains no text, including a response blocked by safety filtering, THEN THE Fier SHALL print an error message stating that the API returned no text and including the block reason when the response provides one to standard error, and SHALL exit with Exit_Code 1.

### Requirement 6: Report API and Network Errors

**User Story:** As a user, I want clear error messages when the API call fails, so that I can tell what went wrong and fix it.

#### Acceptance Criteria

1. IF the Gemini_API returns an HTTP status code of 400, 401, or 403, THEN THE Fier SHALL print an error message that contains the HTTP status code and the message from the Gemini_API response body, and that states the API_Key may be invalid, to standard error, and SHALL exit with Exit_Code 1.
2. IF the Gemini_API returns an HTTP status code of 429, THEN THE Fier SHALL print an error message that states the rate limit or quota was exceeded to standard error, and SHALL exit with Exit_Code 1.
3. IF the Gemini_API returns an HTTP status code of 500 or higher, THEN THE Fier SHALL print an error message that contains the HTTP status code and states that the service has a problem to standard error, and SHALL exit with Exit_Code 1.
4. IF the request cannot reach the Gemini_API because of a network failure, THEN THE Fier SHALL print an error message that contains the failure cause to standard error, and SHALL exit with Exit_Code 1.
5. IF the Gemini_API does not respond within 60 seconds, THEN THE Fier SHALL print an error message stating that the request timed out to standard error, and SHALL exit with Exit_Code 1.
6. IF the Gemini_API response body is not valid JSON or lacks the expected response fields, THEN THE Fier SHALL print an error message stating that the API response was unreadable to standard error, and SHALL exit with Exit_Code 1.
7. WHEN an error occurs, THE Fier SHALL print the error message as a single line that begins with `Error:`, without a Python traceback.

### Requirement 7: Deliver the Result

**User Story:** As a user, I want to see the simplified article in the terminal or save it to a file, so that I can read it right away or keep it for later.

#### Acceptance Criteria

1. WHEN the user does not supply `--output`, THE Output_Writer SHALL print the Simplified_Text followed by one newline to standard output.
2. WHEN the user supplies `--output` with a file path, THE Output_Writer SHALL write the Simplified_Text followed by one newline to that file as UTF-8 text, replacing any existing content of the file.
3. WHEN THE Output_Writer writes the Simplified_Text to a file, THE Output_Writer SHALL print a confirmation message that contains the file path to standard error and SHALL leave standard output empty.
4. IF the file path supplied with `--output` cannot be written, THEN THE Fier SHALL print an error message that contains the file path and the cause to standard error, and SHALL exit with Exit_Code 1.
5. WHEN the Simplified_Text is delivered successfully, THE Fier SHALL exit with Exit_Code 0.
6. WHEN the user supplies `--output`, THE Fier SHALL validate that the output location can be written before calling the Gemini_API, so that a failed write does not waste an API call.

### Requirement 8: Keep the Implementation Minimal

**User Story:** As a maintainer, I want Fier to be a single small Python file with few dependencies, so that I can run and understand it easily.

#### Acceptance Criteria

1. THE Fier SHALL implement all application logic in `main.py`.
2. THE Fier SHALL run on Python 3.9 or later using only modules from the Python standard library.
3. THE Fier SHALL call the Gemini_API through the Gemini REST endpoint using the Python standard library HTTP client.
4. WHEN `main.py` is run as a script, THE Fier SHALL execute a `main` function that returns an Exit_Code to the shell.
5. WHEN `main.py` is imported as a module, THE Fier SHALL perform no network calls, no file reads, and no output.
6. THE Fier SHALL expose the Env_File parsing, the prompt construction, and the response extraction as separate functions that tests can call without network access.
