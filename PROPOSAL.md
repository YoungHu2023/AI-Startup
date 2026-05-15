# LLM Startup

## One sentence description

This is an extremely experimental project aiming at constructing a team of self-evolving LLMs to recursively research/develop/deploy/maintain software that has real-life productivity, on its own.

## Past project reference

No reference. [Stub Repository](https://github.com/YoungHu2023/AI-Startup/).

## Planned technologies

The project would mainly use Python. The OpenAI Agent SDK and the LiteLLM API will host and operate a set of LLMs from different sources, like OpenAI and Anthropic. A frontend dashboard using React should also be constructed and maintained.

## Rough architecture for first deliverable

The project involves running a set of LLM agents concurrently. They should be working on the different parts of the same project. The roles include:

- CTO - manages the overall direction that this "company" wants to go, i.e., WebApp or mobile, what stack of technologies to use, etc.
- COO - organize "meetings" between LLMs, so that they can discuss and update each other.
- "Human" Resource Manager (aka LLM Resource Manager) - arguably the most important role. It should talk, inspect, and evaluate the capability of other LLMs (and itself?), update their prompts and workflows. If a new model is available, recruit them!
- CIO - also very crucial. It should launch internal projects that update the structure and implementation of the current "company" based on internal review/investigation and outside feedback.
- Product Manager - proposes development plans, writes documentation, splits workload among developers
- Frontend Engineer - develops frontend UI logic, etc.
- Backend Engineer - builds APIs, services, databases, etc.
- UI Designer - designs nice-looking UIs and refines user interaction logic
- QA Engineer - tests the software according to the documentation

These roles could be created and deleted (fired!) based on need by the HR/LLMR. Each role has its own workspace to store memory, alongside the project workspace. They should be exposed to a slightly different set of tools.

Special workspaces:
- Meeting Room: LLMs meet and discuss development
- Pair Programming: LLMs could work together
- Study Room: hop on GitHub to grab the latest set of knowledge related to the current project and self-develop skill sets
- CEO's Office: LLMs can (some should) come in and report to YOU!

## After the first deliverable goals

More roles, like:
- CFO - instead of money, it should manage the _token use_ of all the "employees", so the cost stays reasonable
- DevOps Engineer - deploy and maintain the software through an automated pipeline
- Customer Service - help the users of products, scrape user reviews, and reply
- Hallucination Control/Observer/Firefighter: Supervise the models, make sure data matches the decision, and report system-wide failure directly to the User as an outsider.

Very likely, Phase 1 is already too much work. In such a case, I can move the self-evolution part (HR and CIO) to the final submission. But if I have time to go even crazier, I could deploy _local models_ so they can actually _fine-tune themselves_ using the latest tech scraped from the Web!
