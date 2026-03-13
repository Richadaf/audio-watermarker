# Contributing

Thanks for contributing to `audio-watermarker`.

## Development Setup

1. Create and activate a virtual environment.
2. Install dependencies:

```bash
pip install -e ".[test]"
```

3. Run tests:

```bash
pytest -q
```

## Contribution Guidelines

- Keep changes focused and readable.
- Add or update tests for behavior changes.
- Preserve CLI backward compatibility when practical.
- Prefer explicit, predictable behavior over hidden defaults.

## Pull Requests

- Include a concise summary of the change.
- Link related issues when available.
- Confirm tests pass locally before requesting review.

## Reporting Issues

When reporting bugs, include:
- OS and Python version
- command used
- full error output
- minimal reproducible input files/steps
