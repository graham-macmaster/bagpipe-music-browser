# Accuracy eval

Each case is a folder in `eval/golden/` (gitignored: the scans are copyrighted):

    golden/<case>/source/        PDFs or images
    golden/<case>/expected.json

`expected.json` lists every tune you see, labelled by hand from the pages:

    {"tunes": [{"title": "...", "tune_type": "march", "time_signature": "2/4",
                "parts": 4, "pages": [1]}]}

- `tune_type`: march, retreat_march, strathspey, reel, jig, hornpipe, slow_air,
  piobaireachd, waltz, polka or other.
- `time_signature` and `parts`: `null` if the page does not show them.
- Leave a field out to skip scoring it (for example `parts` of a piobaireachd).
- A part ends at a double bar line; first and second endings belong to one part.
- `parts` for piobaireachd is the ground plus each variation.
- `pages`: positions within `source/`, counting from 1 in natural file order.

Run from `backend/` (it shows the estimate and asks before spending):

    uv run python -m eval.score
    uv run python -m eval.score --model claude-sonnet-5-5
    uv run python -m eval.score --model claude-opus-5-5

Tunes match on title similarity of at least 0.8. The field columns are the share
of matched tunes that agree exactly. Results are cached per model in
`golden/<case>/.work`.

## Results

Not yet measured.
