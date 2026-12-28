FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE requirements.lock ./
COPY alibi ./alibi
COPY simulator ./simulator
COPY evaluation ./evaluation
COPY playbooks ./playbooks
COPY prompts ./prompts
COPY config ./config
COPY schemas ./schemas
COPY examples ./examples
COPY tests ./tests
RUN pip install --no-cache-dir -c requirements.lock -e '.[dev]' && python -m pytest -q tests/test_rule1_read_only.py tests/test_rule2_isolated_replay.py tests/test_running_example.py
ENTRYPOINT ["alibi"]
CMD ["demo", "--out", "/out/demo"]
