# Graders

Mini-project specs reference a grader name to describe how results are evaluated.

Current graders:

- artifact_presence: checks that expected artifact paths exist in the project root.
- llm_judge: sends mini-project expectations, deterministic artifact/test results, and project
  evidence excerpts to the configured current model through LiteLLM; records `accuracy_score`,
  `hallucination_risk`, and judge findings in the eval JSON.

When adding a new grader, update the eval runner and document expected inputs and outputs here.
