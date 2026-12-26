# Ask page: plan

> **Goal:** type an NBA question in plain English and get an answer worked out by a database query,
> with the query shown so it can be checked.

**Status: slices 1-3 are built. Haiku is not connected, so the page only answers the sample questions
in `ask/saved_responses.json`. How well Haiku writes queries has not been measured.**

## Decisions

| Decision | Choice |
|---|---|
| Where | A new "Ask" page in NBAforecast, using the existing FastAPI backend and website |
| Data | The 2025-26 season already in Postgres. Older seasons from hoopdata may come later |
| AI model | Claude Haiku 5.5 writes the SQL. No API credits yet, so build against saved answers first |
| Answer | A sentence for the main answer, a table when there is more than one row, "show query" on both |
| Can't answer | Say so and give the reason. If a name matches two players, ask which one |
| Season type | Regular season only unless the question says otherwise, and the answer says which was used |
| Follow-ups | Not at first. Each question stands alone |
| Spending limit | 100 AI questions a day |
| Repeated questions | Same wording (ignoring capitals and punctuation) reuses the saved query without calling the AI. The query is run again, so the numbers stay current |
| Similar questions | Used as examples for Haiku (RAG), never as a direct answer. See below |
| Good enough | 45 of 50 test questions right, and no made-up answers to the ones it should refuse |

## Safety

- A separate Postgres user that can only read the tables this page needs.
- One `SELECT` per question, with a time limit and a row limit.
- Only listed functions can be used, and nothing that joins text or builds lists, so a query can't fill
  the memory.
- `shots.event_num` is hidden, because it is numbered differently from `play_by_play` and `assists`.
- The season type and games minimum in the answer must match the query. "Who had the most" answers name
  the column they rank by, so a tie is pointed out.

## Questions to cover

Checked against the database on 2026-12-25, with the missing games below still missing.

| Topic | Example | Answer |
|---|---|---|
| Season averages | Who averaged the most points? (50+ games) | Luka Dončić, 33.5 |
| Single games | What was the highest-scoring game by a player? | Bam Adebayo, 83 on 2026-03-10 |
| Team records | Who had the best record? | OKC, 64 wins in 81 loaded games |
| Shooting by area | Which corner has the better three-point %? | Left, 38.8% vs 38.6% |
| Player vs team | How did Jokić do against the Lakers? | in `questions.json` |
| Home vs away | Which team was best at home? | in `questions.json` |
| Clutch | Who scored most in the last 5 minutes of close games? | in `questions.json` |
| Assist pairs | Who did Luka assist most? | Deandre Ayton, 109 |

Clutch means the last 5 minutes of the 4th quarter or overtime, with the score within 5 points before
the play.

Refuse: positions, height, age and conference (those columns are empty), salaries, injuries, other
seasons.

## Similar questions (RAG)

Keep a set of questions with checked queries. For a new question, find the few most similar ones and
send them to Haiku as examples. Haiku still writes a new query.

Similar questions do not share an answer directly, because a small change in wording can change the
answer: "Luka's points at home" and "Luka's points away" look almost the same to a similarity search.

**The examples must never include the 50 test questions**, or the score would measure copying. The saved
samples will be examples, so they use different questions; a test checks that no wording is shared.

Added after Haiku has been scored without it, so the 50 questions show whether it helps.

## Slices

1. **Built.** One season-average question works from the question box to the answer, using a saved AI
   answer.
2. **Built.** The other topics, with at least one saved sample each, and the 50 test questions with
   checked answers.
3. **Built.** Assist pairs, in the `assists` table, rebuilt after each ingestion. Plays name the passer only in text, like `(Dort 1 AST)`, so match those names to
   players. Check: 69,486 assists in both the plays and the box scores.
4. Not started. Connect Haiku and score it on the 50 questions, and add the daily limit. **Needs API credits.**
5. Not started. Similar questions as examples, then score again.

## Later

- [ ] **Load the 5 missing regular-season games.** 1,225 of 1,230 are loaded. Until then, answers are
      right for the loaded data but can differ from official totals. Games missing per team: ORL 3,
      MEM 2, DAL 1, DET 1, NYK 1, OKC 1, SAS 1.
- [ ] Follow-up questions.
- [ ] Older seasons from hoopdata.
