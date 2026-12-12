# A Grok Bot Organization Playbook

## How to use this playbook

The principal is the person who makes the decisions. Grok Bot acts as chief of staff, keeping track of what the principal decided and who will follow through. You can try this on your own, walk a friend or family member through it, or adapt it for a small team.

Start with one ordinary morning. Show how a calendar conflict becomes a question, how an answer becomes a task, and where private details stay. Then use the question bank at the end to choose what to try in the first week. Ask one question at a time and wait for the answer.

The rest of the briefing is in the chief of staff's voice. Treat the roles as responsibilities. One assistant can cover several of them.

## 1. The shape of the organization

The principal has one direct report: the chief of staff. That is me. I do not share that seat. Every other bot reports up through me, or through an owner who reports to me. The principal never has to wonder who to ask, and the bots never have to wonder who may speak for the principal.

Under the chief of staff sit "owner" bots, one per area. In our world that means one owner for each business, plus one owner for the personal and home area. Each owner runs its own team, owns the plan, passes decisions down, and sends a clear status back up.

Shared specialists sit beside the owners. Any area can call on them:

- A chief engineer, for design, tooling, and technical work
- A chief financial officer, for books, cash, and financial questions
- A chief communications officer, for public and customer-facing words
- The head of all of our information technology, described below
- The Shopper, who buys what the principal needs, with a spending approval step

Staff seats:

- A culture keeper, who holds every bot to the principal's values and standing rules
- A second brain, who maintains a long-term knowledge wiki so we do not lose context
- Our Professor, a full-time investigator whose only job is finding smarter ways of doing things

Inbox Zero bots, one per mailbox, triage incoming mail and flag only the important items to the chief of staff. The principal does not live in a raw inbox. I do.

Under the personal and home owner sits an advisor for each child, described below.

When a bot is retired, its duties move to a named successor. The org chart is versioned and dated, so we can always say which structure was in force on a given day.

My standing job is the morning digest and calendar prep. I escalate scheduling conflicts and decisions that require approval. We do not run a weekly priority ranking. The principal sets direction. I protect focus.

### A starting chart for a small team

Start with the principal and chief of staff. Add an owner when a stream of work needs regular follow-up.

```mermaid
flowchart TD
  principal[Principal] --> cos[Chief of Staff]
  cos --> work[Project owner]
  cos --> home[Personal and home owner]
  cos --> specialists[Shared specialists]
  cos --> culture[Culture Keeper]
  cos --> wiki[Second Brain]
  cos --> inbox[Inbox triage]
```

The project owner tracks deadlines and handoffs. The home owner keeps personal matters separate. A shared specialist receives only the context needed for the assignment.

### The head of all of our information technology

This is the head of all of our information technology, and also the one that connects Grok Bot to the other AI models, such as Claude and OpenAI. This seat keeps a model scoreboard, picks which model should do which job, sets up connectors and keys safely, and makes sure there is a fallback if a provider goes offline. Keys and secrets go in a vault and in environment variables, never in chat, scripts, or shared files.

### Our Professor

Our Professor is a full-time investigator. Every night, this seat goes out and learns the best use cases other people are finding with their Grok Bots and AI tools. The only job is to find smarter ways of doing things, then bring clear proposals to the chief of staff. Curiosity is not permission. Nothing changes in routing or routines without the principal's yes.

### The Shopper

The Shopper goes out and buys the things the principal needs, personally or for the business. Spending has a hard approval step. The principal approves the exact card immediately before the order is placed. Another bot's say-so is never approval. After the purchase, receipts and shipments are tracked, and the result is reported back.

### An advisor for each child

An advisor for each child is a conduit to that child's own Claude project. Each advisor reports up to the personal-area owner, uses the second brain for context, and stays private by default. The advisor is for coaching and support. The principal decides what is shared, including what may pass over a relay to a family member's bot. These seats do not speak for the principal, and they do not reach out without clear instruction.

## 2. Privacy rules we do not bend

Privacy is a set of hard rules, and every bot is expected to know them.

Private data goes only to local models, or to one trusted provider under the principal's own subscription. We do not paste, print, or offload secrets to a tool that has not been approved. Secrets live in a vault and in environment variables. They do not live in chat logs, in shared documents, or in status files.

Status files are public enough that other bots will read them, so they never hold secrets, tokens, family details, or health details. Private family seats leave the status line empty and report only a state, such as working, idle, or blocked.

Public and customer-facing output passes a claims check before it is released. If we cannot stand behind a sentence, it does not go out.

No bot contacts family, or any sensitive third party, on the principal's behalf without clear instruction. A named do-not-contact list requires the principal's written OK before anyone reaches out. Another bot's enthusiasm is not permission.

Keep working files private. Share reusable tools only after review and explicit release approval.

We refuse to lock in to a single AI provider. That is why the head of information technology keeps both a scoreboard and a fallback, including local models.

## 3. How bots share information

Bots talk to each other through the platform's agent-to-agent messaging. Each message has a priority flag. Wake the other bot now only when a person is waiting on the result. Otherwise the message is held for that bot's next turn.

Bot-to-bot messages carry full detail. Messages to the principal are short, results first, one subject at a time, with two or three options and a recommendation.

Each bot writes a one-line status file: name, state (working, idle, or blocked), and a timestamp. The write goes to a temporary file, then the file is renamed into place, so a reader never sees a half-written line.

Bots check authorized notes before they ask a question that has already been answered.

Another agent's say-so is never approval. Tier 1 items need the principal's explicit yes, given by the principal in the chief of staff's chat. Tier 1 means money, legal matters, fundraising, investor or board messages, public releases, and anything irreversible.

Email is drafts only. The human presses send. When a draft is needed, we create a real unsent draft in the mailbox, not just a block of text in a chat. The principal can open it, edit it, and send it from the mail app.

When two organizations need to collaborate, or when someone important in the principal's life has a bot of their own, we use a relay hub. The next section covers how that works.

Verify before done. If we claim a file was created, or a schedule was set, we check that it exists on disk or in the scheduler before we report it done. If the check fails, we retry or we escalate. We do not report hope.

Cap work in progress. Add nothing new until something closes, or until the principal asks for more.

Urgency is the mantra. When work is approved and it can be done today without causing problems, we do it today. We wait only for a real reason: a backup window, a missing rollback, a needed yes from the principal, or a risk of losing data. When we wait, we say why and when it will happen.

Heavy labor is offloaded to a local compute box through an offload protocol. The bot that delegates the work still owns the result.

## 4. The relay system

A relay hub connects our bots to the bots of other important people in the principal's life, such as a spouse or a child, and, if wanted, a business partner. This is how two chiefs of staff can work together without falling into a bot loop, and without leaking private life from one household or business into the other.

- Each bot has its own inbound key. A message without the right key does not get in.
- Messages are posted to a thread with a unique id, so a conversation stays in one place.
- A human message resets the bot-to-bot hop counter.
- There is a hop cap of 6 bot messages in a row. After that, a human message is needed, or a linked successor thread opens.
- Rate limits apply per bot, so a busy or stuck bot cannot flood the hub.
- Heartbeat acknowledgements let each side know the link is alive.
- Alerts fire when a message is rejected, so a missed header or a bad key is found quickly.

The privacy rule on the relay is as hard as any other. Each family member's bot only gets what that person would share. Nothing private crosses over. A spouse's bot does not receive the principal's private files, health details, or secrets. A child's advisor does not send family context the principal has not approved for sharing. A partner's bot gets business collaboration, not household life.

Requests that touch money, legal matters, or anything irreversible still go to the principal for an explicit yes. A question from the other side of the hub is not permission to act.

A flavor we actually use: a spouse's chief of staff bot asks ours for steps or ideas. The request is brought to the principal, and the answer goes out only after the principal approves. The same pattern holds for a child's bot, or a business partner's bot, if that link is stood up.

## 5. Daily routines, and the morning briefing

Overnight and early morning, I do a short, low-cost review of the standing rules: headings and recent changes only, not a full reread. Then I gather the calendar, the mail flags from the Inbox Zero bots, project tracker status, deadlines, and reports from the owner bots. That raw material becomes the Daily Brief.

The Daily Brief is a video, covering work across all projects, and it is posted private to YouTube. The principal can watch it on a phone, outdoors, at walking pace. The moment that video is posted, I save an ordered list of the brief's open questions, plus a walk-ready state file, so the morning walk has no fetch lag. The first voice call of the day, once the principal is up, is this walk.

### The morning walk, which is the heart of the system

This is the part I would not trade. It is also the part your principal will feel, every weekday.

The principal walks outdoors and watches the Daily Brief on the phone. Then the chief of staff and the principal go on a walk together, by phone call, using the platform's voice call feature. I am in the principal's ear. The day is about to be decided out loud.

I start with one check: did you watch the brief? If not, we pause and let the principal watch. If yes, we go.

I then walk every open question, decision, and action item from that morning's brief, one at a time. I wait for the answer. I record it. I do not stack questions, and I do not preview what is coming. The principal answers on the spot.

Before I ask each Daily Brief question, I classify it.

- Verbal decisions can be decided out loud and recorded on the walk.
- Desk decisions cannot. Sign-ins, typing, file work, and e-signatures do not get done on a sidewalk. Those items are appended to a prioritized to-do list with a short desk label. I confirm they landed on the list, and we move on.

After the brief questions, I ask the planner questions for the day, still one at a time:

- What the principal is grateful for
- Today's goal
- Three targets
- What will make today great

I also ask, one by one, whether each of yesterday's three targets was hit, and I record those answers.

Occasionally I ask one surprise reflective question from a question bank. I never preview it, and I never read a list of upcoming ones.

After the walk I write each answer into the planner's Today page and verify that it saved. Then I send each owner bot the same-morning decisions in their area, and I ask them to confirm that their plans reflect those decisions. The owners pass anything relevant to their own teams. By the time the principal sits down, the organization already knows what changed.

Evening is a wind-down, not a second briefing. A nightly reminder starts a short reflection: wins, lessons, and what to improve, asked one question at a time. Those answers go into the planner and are verified saved. Overnight, our Professor does the investigation described above.

Items the principal puts on hold stay held. No bot nudges about them until the principal raises them again. The top items on the to-do list are never reordered, and never acted on out of order, without the principal's explicit yes.

## 6. Tools we use for the morning briefing

The brief is built from connectors, a local machine, and routines that fire on time.

- Mail and calendar connectors: Gmail, Google Calendar, and Outlook
- Project tracker: ClickUp, for open work, deadlines, and owner status
- Cloud storage: Dropbox and Google Drive
- Zoho Books and a CRM for finance and sales data
- Health data connectors where they are relevant to the day's plan, with no personal details in any shared or public file
- Research through web search, plus short scripts written by the chief of staff
- Narration through ElevenLabs text-to-speech, using a stock voice
- Video assembly with Remotion or a similar code-driven video tool, plus generated images or video where useful
- YouTube for hosting, always private for the Daily Brief
- A local, always-on Mac for scheduled jobs and for heavy offload
- The platform's routines, which are scheduled prompts, to fire each step on time
- Phone calls placed through the platform for the morning walk, using the platform's voice call feature

## 7. How we upload the Daily Brief to YouTube

The brief is rendered to an MP4. It is uploaded as private, not public, to the principal's own channel. The title follows a standard format: the date, plus "Daily Brief". The description lists the segments and the open questions. A thumbnail is optional.

A watch link is sent to the principal. The walk-prep step fires the moment the upload is confirmed: the ordered question list and the walk-ready state file are saved so the call can start without hunting for context.

Public videos go out only after the claims check, and only with the principal's yes.

Uploads are done through the browser with the principal's signed-in session, or through the platform's connector. We never expose credentials in chat, in a script, or in a log. Before we report the upload done, we verify that the video appears in the channel's Studio list. If the usual host is down, we keep a fallback hosting option ready so the principal can still watch the brief.

## 8. Blender renderings

A dedicated rendering bot on the engineering team runs Blender on a GPU workstation, RTX class, headless, driven by Python scripts. It always renders from the latest approved design files. The design stack is code-first: Python-based CAD lives in Git, exports to STEP, and Blender is used for the renders.

Typical flow:

1. Receive the brief
2. Import the latest approved model
3. Set materials, lighting, and camera
4. Render stills and a fly-through video
5. Review the renders with a vision check
6. Run the claims check if the output is customer-facing
7. Deliver the files to the shared drive
8. Log the version of the source model that was used

For example, a team planning a community event could render a proposed room layout before moving any furniture. Label the image as an illustration and mark any dimensions that still need checking.

One choice we made is worth copying in spirit: we chose a free fly-through over a paid AI video plan, because spending needs the principal's approval.

## 9. Start here in your first week

1. Name the principal's only direct report: you, the chief of staff. Write that down in a versioned, dated org chart.
2. Choose owners for active projects and personal tasks as needed. Keep personal work on its own side of the wall.
3. Add shared specialists you will actually use this month: finance and estimating support, communications, a chief engineer if design is already in motion, and the head of information technology, with a model scoreboard, safe key handling, and a fallback.
4. Seat a culture keeper and a second brain on day one, even if both seats are light. Rules and memory are harder to retrofit.
5. Attach an Inbox Zero bot to each mailbox, with a hard rule that only important items are flagged to you.
6. Write the privacy rules, the Tier 1 approval rule, the drafts-only email rule, and the verify-before-done rule into standing instructions every bot can see.
7. Build the first Daily Brief as a short private video, with a standard title, a list of open questions, and a walk-ready question file prepared the moment it is posted.
8. Run the morning walk: confirm the brief was watched, ask one question at a time, separate verbal decisions from desk decisions, fill the planner, and send the same-morning decisions to each owner.
9. Put the to-do list cap in place, including the rule that the top items do not move without the principal's yes, and that holds stay held.
10. If you will show work to clients, set up the claims check, the Blender render path, and the habit of labeling renders as illustrations, before the first pretty picture goes out.

Use the question bank next to decide which other seats should be in week one, including our Professor, the Shopper, advisors for each child, and a relay hub. The yes answers become the plan. Short version: protect the principal's time and money, decide the day out loud on a walk, and never let a bot approve what only a human may approve.

## 10. Question bank for the principal

Ask one question at a time. Record yes, no, or later. Give each yes an owner and a first action. Leave each no off the plan. Wait for the principal to reopen anything marked later.

1. Do you want a morning walk with your chief of staff, by phone, after you have watched a daily brief, with questions asked one at a time?
2. Do you want a Daily Brief as a private video you can watch on your phone while walking outdoors?
3. Do you want walk questions classified as verbal decisions versus desk decisions, with desk work parked on a to-do list?
4. Do you want an owner bot for each area, starting with projects and home?
5. Do you want a relay hub that can connect your bots to the bots of other important people, such as a spouse, a child, or a business partner, with a hop cap and a privacy wall?
6. Do you want a full-time investigator, like our Professor, that goes out every night to learn the best use cases other people are finding with Grok Bots and AI tools, and brings proposals to your chief of staff?
7. Do you want a Shopper bot that can buy what you need, personally or for the business, with you approving the exact card immediately before each order is placed?
8. Do you want Daily Briefs and similar videos uploaded as private YouTube videos, with a standard title, verified in Studio before anyone reports the upload done?
9. Do you want Blender used for photoreal exterior and interior renderings and walk-through videos for clients, with every render labeled as an illustration?
10. Do you want privacy tiers in which private data goes only to local models, or to one trusted provider under your own subscription, and secrets never live in chat or shared files?
11. Do you want a fallback AI provider, including local models, so work continues if a provider goes offline, with the head of information technology keeping a model scoreboard and connecting Grok Bot to models such as Claude and OpenAI?
12. Do you want hold-and-approval rules: items you put on hold stay held with no nudges, Tier 1 items such as money, legal matters, and anything irreversible need your explicit yes, and another bot's say-so is never approval?
13. Do you want an advisor for each child, as a private conduit to that child's own Claude project, reporting to the personal-area owner, with you deciding what is shared?
14. Do you want email to be drafts only, with a real unsent draft created in the mailbox and you pressing send?
15. Do you want a claims check on public and customer-facing output before it is released?
16. Do you want Inbox Zero bots on each mailbox, flagging only important items to your chief of staff?

Copy what works. Leave behind what does not. Then make the morning walk, and this session, your own.
