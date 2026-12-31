# Daedalus

Measure twice, cut once. That’s what everybody says when they want something done as efficiently and effectively as possible. 

Daedalus strives to measure what’s necessary by pulling into context what’s needed for a certain plan and nothing more, then execute that plan by cutting it into smaller tasks and handing them off to specialized subagents. 

This is made possible by knowledge graphing an entire project in Obsidian through markdown files and having a central Orchestrator agent that utilizes an mcp connection to talk with Claude to use the frontier model’s flagship reasoning to plan, then dole out tasks to cheaper, faster, and more efficient Deepseek V4.1 Flash coding agents that I use through their API, no 5-hour or weekly usage window being a plus.

At its current capabilities, I can:

- Spin up agents as needed, see them work in real-time (Through a pretty beautifully visualized dashboard)
- Plan out multiple changes and longer-horizon tasks
- Use a version control dashboard and specialized agent to test changes and merge conflicts as needed
- Open requisite knowledge notes in Obsidian either as a preview or directly
- Track agent activity qualitatively and quantitatively (Input/Output tokens, what they’re doing at the current moment, their reads and writes)
- Edit plans to my liking, and even approve common practices that agents find helpful to put in a knowledge base that’s shared between all of my projects.

---

<img width="1456" height="918" alt="UsagePlanningSS" src="https://github.com/user-attachments/assets/a04da472-d6bb-4e98-a524-40c22e80f56a" />

This is the main dashboard, where I see the agents work, what they're working on, and anything else I may need to oversee.

The Orchestrator reading what's needed for the plan, and the usage statistics by agent for the day.

---

<img width="1457" height="919" alt="WorkingSS" src="https://github.com/user-attachments/assets/7b233751-e2ae-4026-95bb-ebdb90fed656" />

This shows the agents working on their tasks and talking to each other for clarification or updates on respective tasks.

---

<img width="1354" height="849" alt="PlansSS" src="https://github.com/user-attachments/assets/08522a7a-44b0-45e6-9b9e-10570ee8bb00" />

This is the plans page, and the only plan at the moment, which needed clarification on a couple things from me.

---

<img width="1461" height="912" alt="VersionControlSS" src="https://github.com/user-attachments/assets/a48fae51-22e9-437b-99e8-6d6cb12ee7eb" />

This is my version control dashboard, which visualizes branching and worktrees, as well as being able to directly test versions of the project as needed.

---

## Looking Forward

I believe as of the current moment it’s far better geared towards larger projects, as smaller projects don’t have much context or knowledge notes to connect ideas and plans. A larger project will also benefit more from the efficiency gains of not having to pull the entire project into context and instead what a planned task touches and changes. This is something that I want to change as I’ll eventually chase efficiency improvements when all of the functionality that I want is in Daedalus.

I hope to, in future commits, use Daedalus to keep building up Daedalus. Would be pretty self-fulfilling. Come full circle and all that.

## Run It

(You will need Obsidian on your mac, with a project vault.)

```sh
git clone https://github.com/MohamedElrefaei7/daedalus.git
cd daedalus
uv sync
uv run daedalus new my-project
uv run python -m daedalus.secrets set deepseek
uv run daedalus ui
```

## License

Daedalus is under the [MIT License](LICENSE). The Michroma font it comes with is under the [SIL Open Font License](src/daedalus/web/static/michroma-ofl.txt).
