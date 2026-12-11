"""Month-end close: books, deterministic checks, tools, the agent team and its durable workflow (docs/CLOSE.md)."""

# In production: the release identifier of the deployed close agent (image digest or release tag), stamped on every
#   package, report, trace and evaluation scorecard so a result is tied to the code that produced it.
# In this demo: a label a person bumps by hand when the close's behaviour changes, because there is no release
#   pipeline here; nothing checks that it moves when the code does.
CLOSE_AGENT_VERSION = "close-agent-demo-2"
