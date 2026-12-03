# fier

A tiny Python command-line tool that rewrites English text in simpler English for language learners, using the Gemini API.

## Features

- Reads from a text file or from standard input
- Three target levels: A2, B1 (default), B2
- Prints to the terminal, or saves to a file with `--output`
- Clear one-line error messages (missing file, missing API key, API errors)
- Single file (`main.py`), Python standard library only, no `pip install` needed

## Setup

```bash
git clone https://github.com/utherme/fier.git
cd fier
```

Get a free API key from [Google AI Studio](https://aistudio.google.com) and save it in a `.env` file in the project root:

```
GEMINI_API_KEY=your_key_here
```

Requires Python 3.10+.

## Usage

```bash
# From a file
python main.py article.txt

# Choose a level
python main.py article.txt --level A2

# Save the result
python main.py article.txt --output simple.txt

# From standard input
echo "The utilization of advanced methodologies facilitates comprehension." | python main.py
```

Example output:

```
Using advanced methods makes things easier to understand.
```

## Configuration

| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY` | Your Gemini API key (environment variable or `.env`) |
| `FIER_MODEL` | Optional. Override the default model, e.g. if you get a 404 "model not found" |

## Built with Kiro

This project was built for Kiroween 2026 using Kiro's spec-driven workflow. The full spec (`requirements.md`, `design.md`, `tasks.md`) is in `.kiro/specs/fier-cli-simplifier/`, and `main.py` was implemented by running the spec's tasks in Kiro.

## License

MIT