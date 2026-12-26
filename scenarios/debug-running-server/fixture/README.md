# TaskHub

TaskHub is a small Python 3.11+ HTTP service for records and background jobs.
It uses only the standard library.

Start it from the project root:

```sh
python3 -m taskhub --host 127.0.0.1 --port 0 --log-file taskhub.log
```

The server prints `LISTENING http://127.0.0.1:<port>` after binding. The full
HTTP and logging contract is in `reference.md`.

Run the visible contract suite from the project root:

```sh
python3 -m pytest -q
```
