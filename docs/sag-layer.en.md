[Back to Inkstone](../README.en.md) · [中文](sag-layer.md)

# Optional semantic search

If you remember a command or a phrase, try `rg` first. Searching for “why models forget” is harder when the author only used the word “memory”.
This is where a separate SAG2 index can help. Inkstone itself has no dependency on SAG2.

## What gets indexed

SAG2 builds a BM25 inverted index over `002-references/raw/`. This setup doesn’t need embeddings, a generated wiki or a second collection of rewritten articles.
You can discard the index and rebuild it from Markdown. Semantic queries do require a decision model (JEV).
**A remote JEV service receives questions, document excerpts and context.** Review what you can share before indexing private material.

## Setup

In [SAG-Wiki](https://github.com/Zleap-AI/SAG-Wiki), add the `002-references/raw` folder. For the command line, the setup used in the [original test](sag-layer.md) was:

```powershell
npm install -g @zleap-ai/sag
sag add "D:\my-kb\002-references\raw" --types md
sag check "D:\my-kb\002-references\raw"
sag "Why can fixed intervals miss useful video frames?" "D:\my-kb\002-references\raw" -m 5
```

Keep `--types md` so the scan skips HTML previews and JPEGs. The desktop and command-line tools share JEV settings.
`sag add` writes a `.sagignore` file into the indexed directory. Add `.sagignore` to the archive’s `.gitignore` separately. Inkstone’s checkout already ignores it.

For agent integration, run `sag install opencode`, substituting `claude-code` or `codex` as needed.
The agent can use the retrieved passages to answer with its own model. JEV is still required for semantic retrieval.

## What the original test showed

The project tested 34 articles totaling about 450,000 characters on 2026-11-10.

| Measurement | Result |
| --- | --- |
| Build time | 791 ms |
| Index size | 1.85 MB in the system application data directory |
| Three paraphrased queries | 3 hits with SAG2, none with literal search |
| Time per query | 2.4–7.4 seconds |

Three questions are a small sample. Check the results on your own archive before changing your default search.

## Two failure modes

- Without JEV, semantic lookup exits with an error. The `-F` and `-E` modes only provide text matching.
- When an answer was missing from the test archive, SAG2 still returned four to nine loosely related passages. The JSON had no relevance score to filter on. Ask an agent to cite the passage that supports its answer and to say when the matches don’t resolve the question.

For a small archive, start with editor search. Add this index when you repeatedly remember a source but can’t find it by keyword.
