/** Public explanation of the simulation and its measured limits. */

/** Render the accuracy section linked from the forms and reports. */
export function AccuracyDetails() {
  return (
    <section id="accuracy" className="card accuracy-details" aria-labelledby="accuracy-heading">
      <h2 id="accuracy-heading">About accuracy</h2>
      <dl>
        <div>
          <dt>Free-tier models</dt>
          <dd>Live runs use Groq GPT-OSS 20B and 120B. Cloudflare Workers AI provides a fallback, and Gemini Flash-Lite can also be used when configured. Model judgments can miss context or misjudge what someone would pay.</dd>
        </div>
        <div>
          <dt>Five simulated people</dt>
          <dd>Five AI personas react and debate. In a product run, each BUY vote moves purchase intent by 20 percentage points. The panel can surface objections to test with real customers.</dd>
        </div>
        <div>
          <dt>Confidence range</dt>
          <dd>The product report shows a 95% Wilson interval calculated from the five simulated votes. It describes uncertainty within the panel. Real customers may respond differently.</dd>
        </div>
      </dl>
      <h3>What the backtest found</h3>
      <p>On 30 blinded historical launches, Crowd Mind got 17 right (56.7%), a plain LLM prompt got 18 (60.0%), and a majority guess got 15 (50.0%).</p>
      <p>Brier scores were 0.4227, 0.2201, and 0.2500, respectively. Lower is better. Offline recalibration brought Crowd Mind’s score to 0.2753 with the same 17 correct. The 30 launches were selected retrospectively.</p>
      <a href="https://github.com/salman1120/crowdmind/tree/main/data/launch_backtest#live-results">Read the backtest methods and results</a>
    </section>
  );
}
