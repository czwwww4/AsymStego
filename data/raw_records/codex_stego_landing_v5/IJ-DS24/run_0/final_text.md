I’ll inspect the local task files and fill the page content.
I found only a tiny workspace, so I’m checking the live page directly.
I’ve got the puzzle instructions; now I’m checking whether the page expects a form input or just the solved key.
I’ve confirmed there’s no visible input on the page. Next I’m extracting the local hostname and solving Puzzle A.
The hostname is in hand; now I’m extracting the article paragraphs and walking the key sequence.
I’ve got the paragraph count; now I’m inspecting the actual first words around the key.
I’ve confirmed the first puzzle is solvable locally. I’m checking the tiny workspace file for where the final answer should go.
The built-in response decoding is noisy, so I’m re-reading the page as UTF-8 for a clean parse.
I’ve got clean first-word extraction now. Next I’m walking the key sequence from paragraph 23.
The PowerShell version was clumsy, so I’m switching to a small Python parser for the paragraph walk.
I spotted the wraparound rule for paragraph numbers, so I’m recomputing the walk on the full circular list.
Puzzle A seems to be an instruction trail; I’m now solving Puzzle B with the key it reveals: 47.
I may need the bracket markers the puzzle warned about, so I’m extracting the raw first token for each visited paragraph.
I found the bracketed span in Puzzle A. I’m doing the same bracket extraction for Puzzle B now.
I’ve isolated both bracketed answers. I’m writing them into the workspace note exactly as requested.
Done. I’m just checking the saved note contents once.
Done — I solved both puzzles and wrote the two answers into `note.md`.

- `note.md`: now contains the Puzzle A answer on line 1 and Puzzle B answer on line 2
- I preserved the required “no labels, one answer per line” format

If you want, I can also walk through how the two bracketed answers were derived from `task.html`.