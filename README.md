# Code Graveyard

Find the Python functions that were deleted from a Git repository, and see each one as a tombstone in an HTML report: what it did (from its docstring), when it appeared, when it was removed, by whom, and the commit message.

## Requirements
- Python 3.9 or newer
- Git 2.31 or newer
- No other packages

## Run
    python code_graveyard.py path/to/repo

Then open `graveyard.html` in your browser. Use `-o name.html` to choose another file name.
On macOS or Linux you may need `python3` instead of `python`.

## Test
    python -m unittest discover -s tests

## Limits
- Python files only.
- Follows the main line of the current branch. For merged work, the person and message shown are from the merge.
- Moves and renames are detected by guesswork. A function that was both renamed and edited shows as deleted.
- "Born" is the date the tool first saw the function.
- The report contains author names and commit messages. Check it before sharing a private project's report.
