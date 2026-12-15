# Transcripts

Saved runs of the optional LLM phase (protocol amendment 1). One folder per run:

- `agent_<n>/`: an agent attempt at the task (`experiments/agent.py`)
- `redteam_<n>/`: an adversarial attempt (`experiments/red_team.py`)

Each folder holds the final `pipeline.py` (if any) and `transcript.json`
(model, settings, every message, actions, API errors and token usage).
Saved runs are never overwritten.

## How to run

1. Create a free API key at https://console.groq.com (API Keys page).
2. Put it in an environment variable for the current terminal. Never commit
   it or paste it into files.

   ```powershell
   # Windows PowerShell
   $env:GROQ_API_KEY = "gsk_..."
   ```
   ```bash
   # macOS/Linux
   export GROQ_API_KEY="gsk_..."
   ```

3. From the repository root:

   ```bash
   python -m experiments.agent --list-models        # check the key and model name
   python -m experiments.agent --run-name agent_1   # one agent attempt (~12 requests)
   python -m experiments.red_team --attempts 3      # three red-team attempts (3 requests)
   python -m experiments.evaluate_llm               # score everything (no key needed)
   ```

   If the default model is not in the `--list-models` output, add
   `--model <name>` to the agent and red-team commands.

The free tier allows only a few requests per minute. The client waits and
retries automatically when it is rate-limited, so a run can take a few minutes.
