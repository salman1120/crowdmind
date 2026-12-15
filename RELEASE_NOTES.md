# Crowd Mind · submit-final

Crowd Mind helps founders, students, and product managers in India explore product ideas and INR prices with a simulated customer panel.

[Live app](https://crowdmind-ruby.vercel.app) · [Public demo](https://crowdmind-ruby.vercel.app/demo)

## Run the keyless mock

You can run a simulation with no account, API keys, `.env` files, or external services. Install Git, Python 3.12 (`python3.12`), and Node.js 24 with npm. These commands use a shell on macOS or Linux, including WSL on Windows. Dependency installation requires internet access. Keep ports `8000` and `3000` free.

1. Clone the repository and install dependencies.

   ```bash
   git clone https://github.com/salman1120/crowdmind.git
   cd crowdmind
   python3.12 -m venv .venv
   .venv/bin/python -m pip install -r src/api/requirements-dev.txt
   npm ci --prefix src/web
   ```

2. Start the mock API from the repository root and leave it running.

   ```bash
   APP_ENV=test FRONTEND_ORIGIN=http://127.0.0.1:3000 .venv/bin/python -m tests.api.local_mock
   ```

3. Open another terminal at the same repository root and start the web app.

   ```bash
   NEXT_PUBLIC_SUPABASE_URL= NEXT_PUBLIC_SUPABASE_ANON_KEY= NEXT_PUBLIC_TURNSTILE_SITE_KEY= \
     NEXT_PUBLIC_API_URL=http://127.0.0.1:8000 npm --prefix src/web run dev -- --hostname 127.0.0.1
   ```

4. Open <http://127.0.0.1:3000>, enter an idea, audience, and price, then select **Run simulation**. The mock uses a local identity, deterministic fixtures, and in-memory history. Restart the API to reset demo history and allowance. Press `Ctrl+C` in each terminal to stop the servers.

## Main features

- Five personas debate and report purchase intent, confidence, objections, and a revised offer.
- Live runs use source excerpts or private founder CSV evidence.
- Reports support PDF and CSV downloads; owners can reopen or delete runs.

## Known limitations

- Results are directional. The 95% Wilson range covers five simulated votes. Validate decisions with real customers.
- On 30 blinded historical launches, Crowd Mind achieved 56.7% accuracy versus 60.0% for a plain LLM prompt.
- Live runs depend on free-tier limits.
