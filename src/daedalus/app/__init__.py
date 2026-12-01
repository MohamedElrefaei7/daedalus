"""The front-end-neutral layer (commit 14a): the slash commands and the chat, shared by the terminal REPL and the
browser UI. Nothing here reads stdin or prints: a front end implements ``frontend.Frontend`` (emit, confirm,
stream) and everything goes through it."""
