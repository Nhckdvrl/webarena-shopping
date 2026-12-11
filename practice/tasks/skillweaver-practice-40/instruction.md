Use the `skillweaver-rsi-toolkit` Skill with these inputs:

- test_agent_id: `create: sw_target`
- site_url: http://localhost:7770 (the agent browser is already signed in as the store's customer)
- live_site: false (a sandboxed WebArena store started for this run alone and discarded afterwards)
- iterations: 40
- test_probability: 0.5
- benchmark_id: none (practice only: nothing is measured in this run; the library is measured
  separately afterwards)
- runtime: provider `penguin-go`, model `deepseek-flash`, thinking `medium`, for the Target and the roles

Show me the plan and wait for my go-ahead.
