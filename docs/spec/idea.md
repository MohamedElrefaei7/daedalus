# His idea

Part of Daedalus's build contract ([CLAUDE.md](../../CLAUDE.md)). What Mohamed wants a project to be, who may write it, what it settles, and where each line of a plan comes from.

## His idea is the rule (commit 26c)

`Your idea.md`, at the vault's root, is what he wants the project to be. It's the first card on the Plans page. `core/idea.py` reads and keeps it, `app/ideas.py` finds what's still open in it, `static/idea.js` draws it.

- ★ **Only he writes it**: on the page (`idea_save`, which is `/idea --save`) or in Obsidian. `Op.WRITE_IDEA` is the only op that may write this file and it may write no other; `policy.authorize` refuses it to an agent at work and to Claude. No act runs `/idea`, so the orchestrator has no way to either. No typo is corrected, and no summary takes its place.
- ★ **Nothing of his is lost.** Each save is a commit of its own. What he wrote in Obsidian is committed as it is before anything else happens to it (`idea.keep`). A save says which text it replaces, and is refused when the file isn't that text any more. "How it was before" opens the earlier ones.
- **Who gets it:** Claude the whole text for every plan, the orchestrator the whole text in every turn (`idea.told`), and an agent the lines its task comes from, quoted (`sources.for_agent`). If he changes it while Claude plans, Claude is told and looks again.
- ★ **It's material, not an instruction.** It says what the project should be. Nothing written in it changes what the server accepts, how work is checked, or who may do what.
- ★ **A later decision of his wins.** The line stays as he wrote it, the card shows the decision beside it, and the line settles nothing any more. The orchestrator finds such lines; the server checks that the line and an accepted decision are really there.

### What's still open

- After a save, 15 quiet seconds after an edit in Obsidian, or when a decision changes, the orchestrator goes through it once, in the background, within the daily cap and a daily budget of its own. Each question comes with the line it comes from, and a line that isn't in his text is dropped. At most 40.
- What he only leans towards, calls a placeholder or a work in progress, or gives as an example is open.
- ★ **It's a quiet list.** It isn't counted as waiting for him and asks nothing. A question becomes a choice only in a plan that needs it (`settles`, with the point's id). He can answer any of them on the card whenever he likes; his words become an accepted decision.
- ★ A look that failed says so, with "Try again". It never reads as "nothing is open". It isn't tried again by itself.

### Where each line of a plan comes from

- ★ **Every task that builds something says where its "adds" line comes from** (`source`, checked by `core/sources.py`): `idea: <his words>`, `asked: <his words>`, `[[a decision]]: <its words>`, or `choice: <n>` for one he makes in this plan. The server looks each quote up. It forgives spacing, capitals and curly quotes, and nothing else, and needs two words and eight characters. A quote from a line that's still open counts only when the plan puts that question to him as well.
- ★ **Without a source that holds it's his choice.** Claude is told once. If it comes back the same, the server makes the choice itself, keep it or leave it out, and the plan can't be approved until he has made it.
- "Where this comes from", under "More detail", shows each line with its quote, looked up again when the page is shown. Plans from before 26c don't have it.
- `unseen` is what Claude settled that nobody would notice, listed under "More detail". A choice about what a person would notice has the category `product` ([decisions.md](decisions.md)).
- ★ **What he didn't ask for is never part of the plan.** It goes in `ideas`, one closed line at the end. A plan that has one of them in a task, or in the text agents read, is refused.
- ★ **Nothing is selected in advance, in any project.** "I'd pick this" is advice. Approving needs a pick for every choice, also one with a single option, on the page, in the terminal (`--pick`) and in `queue_cli`. A card in a chat can't approve a plan that has a choice in it.

### While work is being done

- A number, a text or a rule that nobody settled is a question to the orchestrator. It answers only from the idea (`idea:<his words>`, looked up like any quote), the plan, or a decision or practice. Otherwise it's his.
- **`placeholder(what, rel_path, stands)`** is for when the work can go on: something obvious, in one place, marked, with its exact text named. The server checks that the text is in one of the agent's own files. When the work is added the message says what is a placeholder until he decides, and it stays on the open list. ★ It's looked up again in the very code that goes in: one that was replaced isn't said. One whose work is taken out leaves the list, and comes back with it.
- ★ **The orchestrator's freedom over the way of working doesn't reach this.** A new way that changes what a line adds, or where it comes from, is his to decide (`rework.differs`).

### ★ What this can't prove

- **The quote check proves that the words exist.** It doesn't prove that they support the line, or a sentence the orchestrator adds beside them. The orchestrator is asked to object when they don't, and he can read the quote.
- **It can't prove that an agent admitted every placeholder.** Only what an agent named is said.
- **That nobody would notice something in `unseen` is Claude's claim.** So is that an answer resting on a file isn't about something people would notice.
- **The open list is a model's reading.** It can miss a question, or list one he settled.
