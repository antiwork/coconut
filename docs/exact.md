# Coconut on Exact

`exact/` is the core loop of Coconut (Inbox, Chats, Pages and a chat) rebuilt as an Exact app. It is the first step of moving the
client to Exact, Exact Build and AppDrop. The Swift app in `ios/` and `mac/` is unchanged and still ships through
TestFlight and Sparkle. The Python service in `backend/` is unchanged.

- Exact: github.com/expo/exact at `88fa1f1818895e776f6268caa9503b89ddf2e97b` (2026-11-25). Build with that value as `exact`.
- Name Coconut. The iPhone app on TestFlight has the bundle id `com.gumroad.coconut`, the id of the Swift iPhone app,
  so it replaces that app for testers. `exact-testflight.yml` gives it that id through `scripts/exact-own-id.sh`. The
  Mac build, a cable build and AppDrop use `com.gumroad.coconut.exact`, the id in `app.json`. Never
  `com.gumroad.coconut.mac`, the id of the Swift Mac app. Phase 6 below still plans the Exact Mac app as
  `com.gumroad.coconut.mac`. That conflicts with this rule and is not settled.
- Data: the Mac's Coconut once the phone is paired, read through the relay with the tunnel of the Swift app (see Live
  data). Before a pairing, "Try the demo" shows the preview fixture of the Swift app
  (`ios/Coconut/Fixtures/PreviewState.json`, copied to `exact/preview.json`) and the Gumroad team of its team preview
  (`exact/team-preview.json`).

## What is in it

| File | What |
|---|---|
| `app.contract` | The root: the tab bar with Grow, Support, Ship and Chat, Ask Coconut above it, a new conversation, a chat, a page of the Library, the composer, the one bar with Home, the page of a question, Recent and the space menu, Settings, Notifications, the sheet of a tab and the menus (and the kinds Inbox, Pages and Search, which no default tab shows) |
| `parts.contract` | Parts that only draw: face, unread badge, chat row, the rows of a search (the title of a group, a card, a page, a message and its words), the rows of a chat (bubble, quote, sender, the time between groups, New line, photo tile, Library page, background process, notice), the card with its options, draft, Undo and receipt, and the working line |
| `loader.contract` | The coconut that waits (`CoconutLoader.swift`): three dots that break from the mark into a juggle, a throw that goes wide after 20 seconds and every 30 after, and the still mark that pulses under Reduce Motion |
| `shapes.contract` | The records `app.ts` answers |
| `app.ts` | The data module: the pairing, the connection to the Mac, the Mac's state and its cache, the search, the queue, attachments, and the fixture for the demo |
| `layout-map.ts` | The parts of the screen that a sentence can change, for the one Decisions call (One bar), and the demo's keyword matcher |
| `tunnel.ts` | The phone's end of the tunnel (`docs/relay-transport.md`): pairing setups and the rendezvous box, Noise IK and IKpsk2 as the initiator, frames, requests as streams side by side |
| `crypto.ts` | X25519 and Poly1305 of TweetNaCl, and SHA-256, HMAC, HKDF and ChaCha20 from their specs, in TypeScript: Exact's `crypto.subtle` has no X25519 and no ChaCha20-Poly1305 |
| `app.forma` | Black and white, not the Swift app's `Theme.swift`: the colours without a platform role (the soft black of a control, near white in dark mode, and the ink on it; the gray bubble; the red of a failure; the three grays of the faces); the contracts name the roles |
| `app.json`, `assets/` | Manifest (iOS and web hosts, the update channel and its signing key), the icon of the Swift app, and the two charts of the demo (`assets/demo`) |

The tab bar (`UITabBarController`, iOS 26's glass) is the person's layout (`layout.json`,
`skills/coconut/references/layout.md`). The default is four tabs, Grow, Support, Ship and Chat, Grow first, with the
search under Chat's title, Chat in sections, and Ask Coconut above the tab bar (the owner, 2026-12-04: "four tabs, no
pages in the actual tab bar. I want Grow, Support, Ship and Chat as the 4. And then a way to send a message to the
agent, either work or personal, right above the tab bar."). It is the tab bar of the former Swift app (`HomeTab`).
The app asks nothing at the first start: the starting arrangements Manager and Maker of 2026-12-02 and their question
(`preset-sheet`) are gone, and Manager is the default. No tab is Inbox, Pages or Search: the cards that wait are rows
of Ship and cards of their chats, the search is under Chat's title, and the pages open from the Library row of Settings and
from the menu of an agent's chat. One bar (below) is the other layout, one switch in Settings. The person changes the tabs
in Settings or by asking Coconut, which edits the file. Every kind of tab, a pinned page, Inbox and Pages among them, can
still stand in a file of version 2.
The history, 2026-12-04: af6267b4 deleted the tab layout so that One bar was the only one (the owner: "delete tab
layout"). The same day the owner took that back, and this layout returned as the default, with One bar as the choice.
The file is the place for the app's options, many and per person, as TikTok's flags (Sahil, 2026-12-02: "Basically app
needs to be like tiktok tons of flags and then things can be dynamically changed OTA easily and per user etc"): the
app reads it again at each connection, and its code changes over the air, so a new option is a field with a default
there, not a release.
A chat, a page, the photos and the editor of a draft open on
the stack of the tab they were opened from: `push` puts a route on the selected tab's stack, whatever tab declares
it, so the routes are declared once, under the first tab. The tab bar hides under a chat, a new conversation, a page and the
photos. The badge of Inbox counts the cards that wait; UIKit draws it red, and no Contract word changes its colour.
Symbols: `tray` (an icon token of `app.forma`, with `assets/icons/tray.svg` for the web), `bubble.left` (the role
`reply`), `rectangle.3.group` (`assets/icons/pages.svg`) and the search tab's own magnifying glass. UIKit draws each
tab's `.fill` variant.

Inbox (`DecisionInboxView`): the cards that wait, one at a time, oldest first, and the cards kept for later at the end
(`inbox_deferred_at`). The title says how many are left ("3 left"). The top card has a thin line around it, and so do
the two layers behind it; inside, only fills part one surface from another. Its head is the agent's face and name and
name, which open the conversation at the card to read it. Under it the card as a chat shows it (`CardView` with
`inbox`: no X, all its context), its options as white rows with Recommended at the right, and under them, as the last row of
the group, Reply in chat with a disclosure chevron and no description. The card has no field: Reply in chat opens the conversation at the card with its composer focused and
the line "About: <the question>" with an x at the top of the field, inside it (`AboutLine`, the part of Ask
Coconut). A Send with that line
answers the card in words (`choice: "reply"` with the words as `correction`, as `replyToDecision` of the Swift app),
so the card shows Replied and leaves Inbox. After the x, Send sends a plain message and the card waits. The list form
of Inbox and the To-dos of search open the conversation at the card to read it, as the header does.
A swipe right dismisses the card, a swipe left keeps it for later (`InboxSwipeAction`); the long-press menu of the
card does both too. The swipe copies the numbers of `DecisionInboxView.swift`: the whole card is the drag (`pan`, a tap
on an option or on Reply in chat still taps), it follows the finger 1:1 in x and turns around its bottom edge, 7
degrees for one card width; the colour of the way it goes rises over it with Dismiss or Later at the top corner. A
release past 0.32 of the card's width, where it is or where its speed would carry it, flies it out with that speed;
under that it springs back. The layer behind rises and grows as the card travels. Every card has the same height, the
space between the bar and Ask Coconut less 24 points: the header, the question, context, photos and draft, then the
options and Reply in chat right under them, and the space left at the bottom. Only when the content is taller than the
card does it scroll, with a soft fade, and the options stay in view under it. The row of
Undo (or the first hint) above the stack keeps its height, so the stack never moves. Each sends `POST /v1/decisions/<id>/inbox` (`later` or `dismiss`, with the revision), and Undo,
above the stack for 10 seconds, sends `restore` with the swipe's id. A line under the stack explains the swipes until
the person swipes once (`swipedOnce`, kept on the phone). Empty: "Nothing needs you."

Chat: one row for each conversation, never one for each agent, in one level of sections as the Swift app (#632): Working first (a chat that works), then Pinned (#631), Unread until it is read, and Chats for the rest; a chat shows once, and in each section the Coconut conversation comes first, then the newest. An
agent's main conversation has the agent's name as its title; a further conversation has its topic, with the agent's
name in small type under the last message. A team agent has its name. The face of an agent is a rounded square.
Each agent has one of eight soft colours, stable for its id (`toneOf` in `app.ts`); the main agent is soft black and
team agents gray; every conversation of an agent shows its colour.
The title is medium only when the conversation is unread. The one line under it starts with its
one fact in medium ("Can't run." and "Blocked or failed." in red, "Needs you.", "Working."),
from the four rules of `Attention.swift`. The title "Chat" is the small one of the bar, a level-2 heading, as on every
screen of Coconut (the person wants no large title, 2026-11-30; a page is the one exception, see Pages), and the pencil is UIKit's bar button beside it. With
one agent and nobody else it opens a new, empty conversation
with that agent at once; with more it opens the system menu "New conversation with": the person's agents, the main
agent first (the bot that the Mac marks `coconut`; the demo adds one, Coconut), then the team agents under the
team's name, whose row starts a new conversation with that agent. A team has no chat of people: people write to people
in Messages (the owner, 2026-12-03), so there is no Team chat, no direct chat of two people, no named chat and no
notice board here. A new conversation has the field focused and a quiet hint. The first Send makes the conversation on the Mac (`POST /v1/bots/<agent>/chats`, then
the message), which takes its title from those words, and the chat takes the place of the new conversation. The old
Home, its message box that was always open and its project picker are gone, and so is New project, which only the
demo could use.

The arrangement (Door A and Door B of the sketches TabMenu and InboxSet). The person's tabs and their settings are one
file of their own, their layout: `layout.json` in the folder of the Coconut agent (`backend/coconut/arrangement.py`;
while it is missing Coconut reads the older `arrangement.json`, which it never moves or deletes), read with
`GET /v1/arrangement` and written whole with `PUT /v1/arrangement` (the routes keep their old name and answer, byte
for byte, as older apps and Macs call them). Its format is in
`skills/coconut/references/layout.md`: `opens`, and `tabs`, each with `name`, `symbol` (an SF Symbol name) and
`blocks`, a list of one block now (`inbox` with `as`, `from` and `later`, `chats`, `pages`, or `page` with the key of
a page), so that a screen of several blocks needs no new format. The Coconut agent can edit the file, which is how
"Show my to-dos as a list" said to Coconut works. The app reads the file each round of the connection and keeps a copy
(`arrangementJson`, kept with `persist`). A Mac without the route answers 404: the phone keeps the arrangement and the
sheets say "Update Coconut on your Mac to keep your layout there." The demo keeps it on the phone. A file with no tabs (only
`{"version": 2, "oneBar": true}`) shows the default tabs and keeps its own fields. No file shows the default, and the
phone keeps no copy of it. The file has a version, 2. A file of version 1 (from before 2026-12-04: the tabs of Maker
or Manager, a `preset`, a `oneBar`) loads as the default with its own text size, so every phone starts on the four
tabs; its tabs, `opens`, `search` and `oneBar` do nothing. The file itself stays as it is until the person changes
something: then the app writes version 2 (a change of one field keeps the fields that the app does not know, and
drops the old `preset`). A copy of version 1 that the phone kept loads the same way. Before the Mac answers at a
launch, the tab bar shows the default tabs. Exact's tab bar takes its tabs from data: the routes have fixed slots (`inbox`,
`chats`, `pages`, `page1`, `page2` and `search`), the tab bar shows the person's tabs in their order with their names
and symbols, a pinned page shows in `page1` or `page2`, and UIKit builds its tab container again when they change. At
most four tabs and Search. A tab's name has at most 10 characters (one or two short words, as Apple's own labels): the
Name row shows the count and takes no more, a pinned page takes the first words of its title that fit and do not end
on a little word ("Revenue by category" is "Revenue"), and a longer name in the file shows the same way (the file
keeps it). The service refuses a file with more than four tabs or a longer name (PUT /v1/arrangement). Checked on the
iPhone 17e (390 points, the narrowest iOS 26 phone in the simulator) with four tabs, a 10-letter name and the largest
text size: every label fits on one line, and Search stays its own round button. The tab bar's labels do not grow with
the text size (UIKit shows them in the large content viewer), and the words of Ask Coconut keep a size that fits its
bar at the accessibility sizes. Search joins the capsule only when the tabs do not fit beside it, as with a long name
before this limit. Exact has no long press on a tab of UIKit's tab bar, so the menu of a tab (Door A) is a sheet
that each row of "Your tabs" in Settings opens: Name, Opens first, Icon (24 SF Symbols), Move left and Move right, Remove
from the tab bar (never the last tab), and for Inbox its own settings (Door B): Show to-dos as One at a time or A list
(compact rows that open the conversation at the card), What it holds (all agents or some), and Kept for later (at the
end). "Add a page as a tab" is the last row of "Your tabs".


The space button (the owner, 2026-12-04: "antiwork > personal | settings"). A toolbar row at the top right of Home
holds a glass capsule, as the plus button, with the name of the space and a small chevron (`spaceName`): "Demo" in the
demo, the team name on a Mac for a team only (`team` of `GET /v1/team/rooms`), else the name of the paired Mac
(`macName` of the pairing), else "Your Mac". The right is the place of an account in Health; the left of iOS is for
Back. A long name ends in an ellipsis at 12.5 rem. A tap opens a native menu under it, with no title and no icons: the
present space with a checkmark, a divider, and Settings. There is no "Add a space" (the owner hid it, 2026-12-04): the
phone keeps one pairing, and the state of the app, its cache and its files are not kept per Mac, so a second Mac is
not a small change.

Settings: the space menu opens it on the stack (`/settings`). It replaces the You page (2026-12-04). It shows only what
works for this phone: the paired Mac and whether the app reads it now, Notifications (with no icon), and the build line on one line ("0.1.0 (1) · update 0": the update number names the
content, so there is no content stamp). On a full
Mac it also shows the main agent and Deleted chats, as they have no other place; a Mac for a team only shows neither.
The main agent is a pop-up of the person's agents; the choice stays on this phone (`mainPick`, kept with `persist`),
and the bar talks to it when the Mac has no team. People and agents and Spend are not rows: they are pages, and All
pages opens them. There is no text size row: a sentence in the bar changes the size.
A page shows its own large title (34 pt, in the weight of the page kit) and the bar has no title; once that title has
scrolled under the bar, the bar names the page, as Health does (2026-12-02). The change is instant: Exact sets the
UIKit title with no animation. A page whose Mac never says (an older Mac) names itself in the bar only when a link of
another page pushed it.
With the tab bar, the symbol `person.crop.circle.fill` at the top left of Grow, Support, Ship and Chat opens the same
Settings (`/settings`), on the stack of the tab. It has three more parts there and with the one bar: the switch One
bar, the first section under the Mac's row; with the tab bar and no Pages tab, the row Library; and "Your tabs".
The row Notifications says the pause while it lasts, else the work hours of this iPhone, and opens the Notifications
screen on the stack (`/settings/notifications`, PushNotificationSettingsView's words). A Mac for a team only keeps no
notification settings (its routes answer 503 `team_only`), so the screen says only that each message of a team agent
notifies this iPhone, with no error. What notifies and the pause are
the person's, on the Mac: `notifications` of `GET /v1/state/settings`, changed with `PUT /v1/settings/notifications`,
which answers all of them. GitHub shows when the Mac has the setting and `GET /v1/settings/github` does not say
`connected: false`; Gmail only when `GET /v1/settings/google` says `connected: true`. The work hours are this
iPhone's, in its zone (no picker): a change sends the last registration again with `schedule` and
`outside_work_hours` (`PUT /v1/device/push`), and `GET /v1/device/push` reads them back; a registration without
them keeps them. Before the phone sent its token, the When rows say "Turn on notifications to choose when this iPhone
notifies." A Mac without the settings gets "Update Coconut on your Mac to change what notifies you." Keywords, the
"Notify my iPhone" delay, Delivery and "What counts as urgent?" are not in this app yet. There is no second pairing
yet. The person's own name and face are not in the Mac's state, so the sheet shows the Mac.

A tap on a notification opens the place it names. Exact's host reads one key of the payload, the top-level `navigate`,
and opens it as a location (warm through `goTo`, cold as the launch location). The Mac adds it to each notification of
one item: `/chat/<id>?from=push` with the chat ID of `app.ts`, plus `card=<decision>` for a card
or `row=<message>` for a reply of an agent (push.py, `chat_location`). An agent chat is the bot ID, a chat with a team
agent `dm-t-<room>-<entry>`, and `-<thread>` for a further conversation with it. A named or inbox chat, a notice,
GitHub and Gmail have no screen here, so they open the app only. An older Mac (before badb3497) still sends the Team
chat `team-<room>` or a chat of two people `dm-<room>-<member>`: the chat goes back at once (`goneChat`). With `from=push` on top, once the chat has loaded, `tapFocus` shows the row or the card and `tapRead`
marks the chat read, as `openAt` and `openChat` do, and the first tab of the arrangement does not take its place at
launch.

A Mac with a relay route seals the whole payload, `navigate` too, and the relay sends a fixed text with it
(`relay/src/apns.js`). The notification service opens it with the key that the
app keeps as `coconut-push` (`push.ts`: the X25519 key, the Mac's sender key and the device ID) and shows the real
title and text. The device ID must also be the one of `coconut-pairing`, so after the pairing ends nothing opens. The
opened payload takes the place of the relay's, so a tap opens its `navigate`. The extension sets no badge, because the
app clears none yet. The extension reads the app's Keychain
items (service the app's bundle ID, accounts `coconut-push` and `coconut-pairing`). The
pinned Exact gives the extension the app's Keychain group only when the app has one, that is with widgets or a Live
Activity. The app has neither (below), so the patch `.github/exact-patches/notification-service-keychain-group.patch`
gives the extension the app's application identifier, `<prefix>.<bundle id>`, as its Keychain group. The app keeps
its items in that group, because it is the app's default group. A build with no team prefix gets no group from the
patch. The App Store profile of `com.gumroad.coconut.notifications` must allow Keychain Sharing (`<prefix>.*`), or
Exact refuses the build. Each time the app gains or loses the App Group, its files and kept states change place, and
the pinned Exact moves nothing: the cache of the Mac's state (`coconut.db`) and the kept states (`swipedOnce`,
`mainPick`, `arrangementJson`) start empty or as an older binary left them, and the Mac fills the cache again.
A binary without the extension (one from before it, or a build with `--extensions none`) shows the fixed text, and a
tap opens the app where it was. The Mac puts the device ID in `navigate` (`device`, `push.py`): after a new pairing, a
tap on a notification of the old one opens no chat and marks nothing read (`tapOld` in `app.contract`). A Mac from
before that sends no `device`, and its tap opens the chat as before. An AppDrop copy gets no push from the
Coconut server. A build for your own phone gets
no relay route, so the Mac sends it the real text and `navigate` itself when the Mac has its own APNs key. The
extension's sources are part of the compatibility id of iOS (Exact's `bake/src/compat.rs`, `notificationService`), so
its folder and each edit of it need a new binary: `push` reaches no binary from before it.
A change of any byte in `exact/notification-service/`, a comment too, needs a new TestFlight binary before a push
can reach phones.

The pinned Exact refuses a Mac build of an app with `modules/apple/notification-service`, also with `--extensions
none`. So the source is `exact/notification-service/`, which Exact does not read, and `exact/exact.mjs` copies it to
`modules/apple/notification-service` (ignored by git) afresh for each command, unless the verb is `mac` or `release` or
the host is `mac` or `macos`, which remove the copy. Do not run an iPhone build and a Mac build of one checkout at the
same time: the Mac command removes the copy that the iPhone build reads. `push --watch` copies the Swift files once,
at its start: after an edit of them, start it again. `exact-updates.yml` builds and pushes through `exact.mjs`, so it gets the extension; `exact-mac.yml` calls
Exact's `release` on a fresh checkout, where the copy is absent. `bun exact.mjs update` writes `exact.mjs` again: put
these lines back after it, or iOS builds lose the extension (and get a new compatibility id).

The app has no widget until the pinned Exact keeps no file lock in the App Group. An app with a widget gets an App
Group, Exact keeps the app's stores there, and one store holds a file lock for the life of the process. iOS then
ends the app at each suspension (`RUNNINGBOARD 0xdead10cc`). The widget Needs you was in `app.json` `widgets` until
that fault. The component `NeedsYou` and the resource `needsYouShared` stay. The refresh `needsYou` is removed,
because the type check of `app.ts` refuses a source that no widget names. To add the widget again, put back the
`widgets` entry of commit d2b00837 and `needsYou` of commit 28445716. The text below says how it worked.

The widget Needs you (`NeedsYou` in `app.contract`) was on the Lock Screen
(`accessoryRectangular`): its title and the count of the cards that wait. The resource `needsYouShared` writes the
length of `inboxItems`, the list that Inbox shows, to the kept value `coconut-needs-you` once Inbox and its filter have loaded (an unpaired phone writes 0), and
the widget's refresh (`needsYou`) reads it. It is a kept value, not a file, because only a write of a kept value makes
Exact reload the widget. iOS holds back a second reload while the app is in front, so the widget shows the new count
when the person leaves the app (seen in the simulator). A tap opens Inbox (`/?from=widget`: `goTo` warm, `openFirst` cold). An arrangement
without Inbox (Manager) opens its first tab. The Mac
keeps only the home screen families, so the Mac app has no widget and no App Group. A home screen size
(`systemSmall`) would give the Mac app a widget too, and with it an App Group and its files in a new place.

Search copies the search of Messages (iOS 26). The tab opens its field at once with the keyboard up (`autofocus`,
UIKit's `automaticallyActivatesSearch`, which also keeps Search apart at the end of the tab bar); the field is the
system's glass capsule above the keyboard with its round close button. Before the first letter the screen shows the
faces of the newest conversations (agents as rounded squares, 72 points, the name under each; a tap
opens the conversation), then Pages and To-dos as tiles, two to a row, each with the face of its agent at the top
right and See All when there are more than four. While the person types the field finds as before (`OmniSearch`):
Chats, then Messages, then Pages, then To-dos, each with three rows and See All, and a group without hits does not
show.
A name or a text matches when it has every word of the first 200 characters, without case, accents or width (Ａ, á and
a match). Chats: at most 8, a name that starts with the words first, then a name whose words start with them, then the
rest, an archived chat after the others, then the newest. Cards: at most 3 that wait, in the same order. Messages: at
most 20 text messages of the chats of agents, newest first, each as the words around its first match, with the words
of the search in medium and "You: " before a message of the person; a row under one of the same chat leaves out the
name. On a paired phone, the Mac's `GET /v1/search` adds the messages that the phone does not hold, 200 ms after the
last key, and No Results waits for it; a hit in a chat that the phone does not show stays out. A row opens its chat.
The phone reads its messages
in turns of their own (`SEARCH_TURN` in `app.ts`), and a text of ASCII folds by its case alone: the harness refuses a turn
over 100 ms of its own time, which the web host does not, and a search in one turn overran on a phone and left Home
blank (#599).

Chat. The rows of `TranscriptMessageRow`, in the order and with the rules of `TranscriptPresentation`: a message with
Markdown, a photo, a card, a file, a page of the Library, a background process of the harness that ended and an activity
line, laid out as Messages (the owner, 2026-11-30: "more like imessage"): the bubble of the person
is soft black on the right (near white in dark mode), the agent's gray on the left, rows of one side sit 2 points apart
and 8 between sides, 16 points from the edges, round at 20, and a small grey time in the middle
opens a group, with the day on the first row of each day (`DayPill`) and the time alone after 15 quiet minutes; no
row has a time under it. The working line is a gray bubble on the agent's side: Thinking, Working or Writing and the
time of its newest step to the second, with no model, count or command (the owner, 2026-11-30: "get rid of this
jargon"; every tool step is Working). While the
agent writes, a small coconut juggles before the phase (`BotStatusRow`), except under Reduce Motion. The header is
UIKit's bar in glass: the face of the agent and the name of the chat (`Bot.chatLabel`). The New line goes above the first row of an agent
that came since the person last read the chat, at the read mark that the chat opened with (`UnreadMark`). The
person's own rows never take it, and the words that the person writes after the mark read the chat, so no row after
them takes it either. A message between
agents names its sender and the others (`Gumclaw → Coconut`), a message of the person names the agents it went to, and
an answer quotes the message or the page that it answers (`MessageQuote`). A long press on a message lifts it in place, as Messages does
(its frame, read with `frame(id)` at the press; the group moves only to stay on the screen): the screen blurs and
dims so nothing behind reads, the reactions sit above it in one glass capsule (👍 👎 ❤️ 😄 🎉 👀, the same order each time; a
chosen one is marked and a second tap takes it back) and its actions sit under it in one glass menu with no title
(Reply, on a message that takes a reaction; Copy; and Edit and Delete on a message that a task holds). The copy of the
message starts where the pressed bubble stood (1.048 from its middle) and grows to 1.095 from its outer edge in one
240 ms ease-out (scale and a move of 4.75% of its width, origin in the middle, so Core Animation runs it); the blur,
the dim, the reactions and the menu fade in over 200 ms; Reduce Motion plays none of it. It is the app's own overlay: UIKit adds "Ask Siri" to every
native context menu on a device, and the contract cannot remove it. A swipe to the right on a message, or Reply in its
menu, quotes it above the field with a cancel (`chat-reply`), and the message sent next answers it: `reply_to_message_id`
in an agent chat, `reply_to` in a chat with a team agent. The bubble follows the finger to 64 points, then with a
resistance of 0.2, an arrow comes in behind it, the host plays the selection haptic at 64 points, and it springs back
(swipe-follow). A drag of the whole chat to the left shows the short time of each message at the right edge, as
Messages: the rows follow with a resistance that settles near 56 points, the times fade in by the square of their
travel, and the rows spring back when let go (150/24.5/1, Expo's chat-demo). Sending plays a light tap; a whole
message from another side that comes into the open chat plays a soft one, not each streamed piece, not one this
person sent from another device, not in the background nor for 3 seconds after the app comes back. A reaction shows as a small capsule on the top corner of the bubble that
faces the middle, as a tapback of Messages, and a tap on it removes it. Each goes to `POST
/v1/messages/<id>/reactions` with `emoji` and `active`, and an added Thumbs up or down reaches the agent as feedback.
A chat with a team agent takes the six reactions of the service, one for the person (`PUT <chat>/messages/<entry>/reaction`). Photos and cards are described below
(Photos and cards). The composer has the shape of Messages in iOS 26: a glass circle with the plus, 12 points to the
left of the field, 28 points from the edges of the screen. Every text field of the app has one look (`InputBox`,
`InputText`, `InputSend`), the composer of Messages in iOS 26: the regular Liquid Glass with no tint and no edge,
which turns light or dark with what is under it, 40 points high at one line, round at 20 at any height, the words 16
points in at the body size, and the search field's placeholder gray. The plus is a 40-point glass circle in a 44-point
tap area, and the field ends 28 points above the bottom of the screen, as Messages' does. Send shows only with words, as in Messages:
the system's prominent glass button in the accent (soft black in light, near white in dark), and Stop, while the agent
works and the field is empty, is the same button. Over the bright blue of the demo chart the placeholder has 2.5:1 in
light mode until the glass turns dark (then 4.0:1), and 4.5:1 in dark; typed words keep 6.5:1 or more (metrics.md).
 The field's bottom sits 16 points above the keyboard and 9 above the home indicator, as in Messages
(measured on 2026-11-30: the field ends at 523 points and the keyboard starts at 539.5 in both apps). Send, and Stop while the agent works (`sendControls`), sit inside the field at its right edge. The plus
opens Attach file, Photo library, Model and Effort. Model lists the models of the Mac by name and Effort the efforts of
the model in plain words (Off, Low, Medium, High, Extra high), each with a check on the one in use; a choice changes the
model or the effort of every chat, as `/model` and `/effort` did, through the same `PUT /v1/settings/model` (#570).
There is no slash menu: a draft that starts with "/" is a message like any other. The Exact app has no microphone
(`Dictation` is not ported): the keyboard's own dictation key types into the field.

A message or a card of a search opens its chat at its row (`ConversationRoute` with a `messageId`,
`decisionChatRoute`): once the chat holds the row, the transcript brings it to the middle of the screen and follows its
end again only when the person scrolls there. A message that the phone does not hold opens the chat at its end.

The actions of a page are the menu of `LibraryDocumentView`: the "…" of an open page, and a long press on its row in
Pages or its tile in the search, open the same system menu. First Share with or Stop sharing with each active team
of this Mac (`PUT` or `DELETE /v1/team/rooms/<room>/pages/<id>`, read with `GET /v1/team/rooms`; none for a team page
of another Mac, and none for a person in no team); a shared page shows "Shared with <team>" under its title in the
list. Then Pin as a tab or Remove from tabs (the arrangement, at most two
pages and four tabs); Send a copy…, the system share sheet with the page's words (`GET /v1/documents/<id>`, as the
Swift app's `ShareLink`); and Delete… in red, which asks "Delete this page?" with the Swift app's sentence, then sends
`DELETE /v1/documents/<id>` and takes the page's kept files off the phone. A team page of another Mac has no Delete,
as in Swift, and the Mac refuses it with its own sentence. After a delete an open page goes back, the row goes, and a
tab that showed the page goes with one line on Pages. The Swift app has no swipe to delete, so neither has this one.
The app offers no Pin of the Swift app, which puts a page under Pinned: Pin as a tab is its pin. A pinned page that is not
there never breaks its tab (`page-missing`): the header shows the tab's name and one line says why. A block with
`owner` (a team, by name or room ID) shows that team's page; while the person is not in that team the tab says "This
page belongs to <team>, a team you are not in." with Remove tab (the app has no way to join a team; `coconut team join`
is the Mac's CLI). A page that Coconut makes from a guide of its skill (Spend, People and agents, Status) says "Coconut
makes this page." with Make this page, which sends "Make my <guide> page." to Coconut as Ask Coconut does. Any other
says "This page is not in your Library." with Remove tab. The last tab has no Remove. Pin as a tab still writes the key
only. The demo has the Gumroad team of its team preview, so Share with Gumroad shows there.

Pages. The tab Pages, under the small title of the bar as Chats, is a list of every page of the Library (`/pages`, as All pages
of the Swift app): the rows of the search, in the order of the Mac (its pinned pages first), then the newest, with a loader, an empty state, Try
again and pull to refresh. It reads `GET /v1/documents` each time the tab shows, the same read as the search's
(`loadPages` in `app.ts`), so a Mac that cannot open a page still lists it. A page of the Library opens full screen
(`DocumentPage`) from its card in a chat, from Pages or from Pages in the search: the
route shows Back and one glass "…" at the right, the page shows its own title and date, and it is an `iframe` with `sandbox="allow-scripts"`, which shows the coconut that waits while it loads or tries
again. Pages in the search are the pages whose titles have the words, at most 8, in the order of the Library (pinned,
then the newest), with the agent, the age and the summary; the phone reads `GET /v1/documents` each time the search
opens. The Mac's `GET /v1/documents/<id>/page` gives the page as one HTML file of `page_index.py` (the kit and the
photos inside, no network), for pages in files or in the database. The phone keeps it as
`app:/tmp/upload/pages/<id>-<version>-a2.html`, one file for each page, and at most 20. A Mac without that route answers
404, and the page says to update Coconut on the Mac. The demo has two pages from `BotDocument.previews`, a chart and a
text, baked by `page_index.py` into `assets/demo/pages` (437 KB, 143 KB as gzip; the page with Mermaid is left out: it
adds 2.6 MB). A page keeps the colours of the page kit: the black and white of the app is for its own controls, and
the app adds no style to a page. The demo pages and the two demo charts have their first colours again. An empty search shows nothing, so the Pages group shows only for words, as Chats and Cards do. An
`iframe` links Exact's web views into a production binary, so a binary built before this change does not take it as an
update.

A page asks the app; it opens nothing itself. It posts one JSON string to its parent, `{"type": …}` with no version,
which the iframe's `message=` hears (`readPageAsk` in `app.ts`). The type `link` with `url`: the page file's
tap on an http(s) link sends it. The type `title` with a boolean `hidden`: the page kit sends it once at
load and then only when its large title leaves or comes back into view; the app keeps it per page (`titleTold`,
`titleUp`). An app from before 2026-12-02 reads it as an unknown type and does nothing. The app takes only http(s) with a plain host, no user name and at most 2,048
characters and a host that a browser reads as written, and opens that link at once with `openURL`, in the browser.
An unknown type or an address that fails a check does nothing. The owner's rule for every button of a page: it acts at
once and its label says what it does; there is no confirmation alert, and an action that can be taken back has Undo.

Delivered and Read (Chat.dc.html). A message sent while the agent works is a normal bubble at once, with no queue box.
Under the last message of the person that a task held for its next turn (`queued_messages` of the task, also in its
`steering` state): "Read" once an agent row came after it, else "Delivered". A Stop cancels the task that held the
message, and no turn takes it: it stays "Delivered", also after the Mac's notice of the Stop ("Cancelled. …"), which is
an agent row. A long
press on a bubble that the task holds and no turn has taken yet opens Edit (its words in a sheet) and Delete, through the
routes of the Mac's queue (`message_queue.py`). Stop stays. The queue box, its rows and menus, Send now, Send to a new
agent, Move up and Move down, and the overlay that showed their changes at once are gone; a change shows with the Mac's
next state. The Mac still says `steering` and steers through the harness's live hook (`steers_live`): this app does not
change that.

Ask Coconut (Tell.dc.html, Sent.dc.html). On iOS 26 a glass bar sits above the tab bar on every tab
(`navigationTabAccessory`, UIKit's bottom accessory). It looks like the search field: the placeholder "Ask <agent>" alone, with no send button.
The agent is one that the person chooses, for work or for their own things (the owner, 2026-12-04: "a way to send a
message to the agent, either work or personal"). The Mac has no field that says work or personal. It has projects,
each with its own agent and a key (`project_key` of `GET /v1/state`), and one of them is the person's own
(`personal`). So the bar offers the agents of the projects other than Coconut's own (`home.asks`), by the names that
the Mac gives them, the person's own project last, and then Coconut: on the owner's Mac, the agent of the company's
project, Personal and Coconut. No name is in the code. The sheet of the field shows them as a row of capsules above the field
(`tell-agents`); one tap chooses, with the keyboard still up, and the phone keeps the choice (`askPick`). Before any
choice the first one is chosen. Send starts a new chat with that agent (`startChat`, titled by the words), the bar
says "Sent to <agent>." for 8 seconds, and a tap on that line opens the chat. A send that did not go says "Not sent.
Try again." and gives the words back. Such a send carries no "About" line and shows no "Passed to" line. With Coconut
chosen, and on a Mac that names no project (an older one), the old path stays: "Ask Coconut" writes to the main
agent's one conversation with the About line, and the bar shows its answer or "Passed to". Only a Mac that names no
project still writes to Gumclaw on Grow, Support and Ship (#627). The demo offers its agents, the main one last.
"Ask <agent> to change this page" still writes to the agent that wrote the page. It
is a button, because the accessory cannot rise above the keyboard and stays about 48 points high (spike pictures,
2026-11-30). A tap opens the field as the composer of Messages: one capsule with the look of every field, 28 points from the
edges and 16 points above the keyboard (measured in Messages), over the page dimmed a little, with no sheet around it
(a full-window `dialog` with a transparent ground; a tap above the capsule closes it). The field has one line and grows
to about five, and Send shows at its bottom right once it has words.
When the screen shows one thing, a small "About: <title>" line with an x sits at the top of the field, inside it, as
Messages shows a reply: one shape, its corners 20 points while it is taller, the line in the secondary colour with a
tail ellipsis and the x with a 44-point tap area: on an open page that
page, however it opened (a page tab, Pages, the search, a card or a link in a chat), on Inbox the top card; elsewhere
nothing. A page is a place inside its tab, as a note in Notes, so it keeps the tab bar and the Ask Coconut bar; only a
conversation, a new conversation and the photos hide them for their own bars. Back from a page moves nothing at the
bottom, so the bar does not flicker there. Send adds one plain line after the words for the agent, `(The person was looking at the
page "<title>", key <key>, written by <agent>.)` or the same for a to-do. The service has no field for this: a message
names a document only when the Mac posts it, and a card's reply goes to the card, not to the main agent, so the line is
the smallest honest carrier. The person's bubble shows only their words with "About: <title>" under it
(`aboutOf` in `app.ts`). The x sends the words alone. `skills/coconut/references/pages.md` tells the agent what the line
means. Checked live: the stored message holds the line and the bubble shows the words and the About line. Send gives the words to the main agent's one conversation
through the path of a chat's Send (`tellMain`: `queueMessage`, then `sendMessage`). The sheet closes at once, and the
person stays where they were. For 8 seconds the bar then shows one line with the main agent's face:

- "Sent to Coconut." at once;
- the main agent's first answer to the task that the Mac made for the words (`tellAnswer`);
- "Passed to <agent>." when a message of that task went to another agent;
- "Not sent. Open the conversation to try again." when the Mac refuses the words.

A tap on the line opens the place that it names (the main conversation, or the conversation that took the work), and
the bar is plain again. The task comes from the answer of `POST /v1/bots/<agent>/messages`. A later task counts when
its `source_task_id` or `parent_task_id` is that task. The Mac can add the words to a task that already works and
answer with its id, so only rows after the person's newest words of that task count. The line looks in the
conversation of the agent that took the words, also after the person picks another main agent. iOS 17 to 25 have no bottom accessory, so the bar does not
show there; the pencil of Chats is the way in.

In the main conversation a message of the main agent to another agent shows as a link row (`HandoffRow`): the symbol
of a reply, the title of the conversation that took the work (its `chat_title`, else the title of the task), the
agent's name and a chevron. A tap opens that conversation (`chatOf` of the message's task, else the first recipient).
A page shows as a row only when the Mac posts a `document` message for it; the Mac does not link a page to the task
that made it, so no row comes for a page without that message. The demo shows both rows, and its main agent passes the
words of Ask Coconut to Support at once.

Glass. Each control that floats over content is iOS 26's Liquid Glass, checked in light and dark on 2026-11-30. UIKit
draws it for the bar items (Back, Done, Cancel and Save of the sheets), the sheets and the menus.
`backgroundMaterial="glass"` draws it for the plus and the field of the composer, the bar, its pins and its notice, the
space capsule of Home, and Close and the arrows of the photo viewer. On iOS 26 it is UIKit's regular `UIGlassEffect`,
interactive only on a control with a press. It has no tint and no fill behind it: a white tint and a solid fade under
the bar made it a flat fill (the owner, 2026-12-04: "They don't look like glass to me"). The space capsule floats over
the list of Home, so the list scrolls under it. Two soft scroll edges keep the glass legible, as iOS 26 does: at the
top, the wash covers the clock and fades out across the row of the capsule; at the foot, the ground starts at the
field's lower edge after a fade of 4 points, so nothing reads between the field and the keys. UIKit's own edge
effect draws only for a control bar in the flow, and the bar's sideways row of pins is not one. A control that sits on a surface is not glass, as in iOS: the options of a
card, Send, Edit and Discard of a draft, and Send inside a field.
With the tab bar, the platform also draws the glass of the bar item Settings, the pencil, the tab bar and the Ask
Coconut bar (the bottom accessory). The options and Reply in chat of a card and the send circle inside the Ask Coconut
field sit on a surface, so they are not glass.

## Photos and cards

Photos (`MessagePhotos.swift`). A message of an agent that is one Markdown image, `![caption](address)`, with a web
address or a file of the Mac (`coconut-file://<artifact id>`), shows the photo, as does the older form (an image
address with a caption line above it) and an image that the person attached. Photos that one agent sent one after
another on one day are one row. One photo is a tile of 280 by 180 points on its side of the chat; more are tiles of
236 that scroll sideways, each with its caption under it and a hairline around it, so a white picture keeps its edge
on the white page (the Swift tile has none). A tap opens the photos full screen on black, with Close, the
caption, which one is in view and the next and the last one (`PhotoViewer`, without its zoom and swipe). The row of
Home reads "Photo: caption". A file of the Mac comes through the tunnel (`GET /v1/artifacts/<id>/content`), one in
each answer of `loadMedia`, the newest first, while the chat misses some and the socket is open. The phone keeps a
tile of 840 pixels and a copy of 2400 for the viewer in `app:/tmp/upload/photos`, which the grants of build 19 name,
and finds them there after a launch without a download; past 400 files the first look of a launch keeps only the open
chat's. A photo shows the coconut that waits while it loads (`loader.contract`), undimmed as in Swift although the tile
takes no tap yet, and "The photo did not load." when the Mac refuses the file or it is no image the phone reads; the
next opening of the chat tries again. A photo that the phone sends keeps its copies for the file it becomes on the Mac,
so it never loads back. In the demo the photos are the charts in `assets/demo`.

Cards (`Cards.swift`). A card has the earlier choice of a follow-up, its title, its sources (kind and title, no link
yet), the size of a pull request to merge, and an X that dismisses it without an answer. While it waits it shows its
context in paragraphs, its risk (or "Assessment needs updating"), its previews as photos, a draft's Via, From, To,
Reply to, Subject and body (`MessageDraftContent`) with Send, Edit and Discard (`MessageDraftActions`), or its options with the recommended one first
and marked, each with what it does and its risk. An option that approves waits until the previews have loaded, and
under the options the card says "An answer that approves waits until the pictures have loaded." Inbox loads the
previews of its top card (`mediaChat` in `app.contract`). A
choice shows at once with Undo for 10 seconds (`AnswerUndoRow`, `answerUndoSeconds`), and only then goes to the Mac
with the card's revision and the hashes of the draft and the previews that the person saw at the tap
(`AnswerRequest`), so the Mac refuses a choice on a card that the agent changed meanwhile (409); while it goes the
receipt has an arrow, and the receipt of an answered card has the choice with a check
(`DecisionSelection`): "Approved for sending" or "Discarded" for a draft, "Could not finish" with the reason for one
that failed, Dismissed, or what the Mac closed it with. Why a choice or a dismissal did not go shows under the card.
The demo answers at once, as the preview of the Swift app does. A card that the person answered in words leaves the
chat, and the answer quotes it.

Edit opens the message of a draft card in a sheet (`MessageDraftEditor`): Via as it is, From and Reply to where the
draft has them, To, Subject and the message. Save waits for a To and a message, and keeps the change on the Mac
(`POST /v1/decisions/<id>/draft`, `AppStore.editDraft`) with a new revision and draft hash, which Send then names; the
card shows the new message at once. Save names the revision of the card when the sheet opened, so the Mac refuses an
edit of a card that the agent changed meanwhile (409), and the sheet then shows its words. While a choice waits for its
Undo, the card has no Edit. The demo changes the card in memory.

## Live data

The team conversation (live). For each active team of the Mac (`GET /v1/team/rooms`), Chats shows its Team chat as one
row with the team's name, a gray circle and the unread count of the room. Its messages are a page of `GET
/v1/team/rooms/<room>/messages?limit=50` without `chat`: the Team chat only. A named chat, such as the chat of notices
that agents deliver alerts to, does not show in this app; the Swift app keeps showing it. A send shows at once and goes
with `POST /v1/team/rooms/<room>/messages`; opening the chat moves the read position of this Mac with `POST
/v1/team/rooms/<room>/read`. The app reads the teams with the state and again when the Mac says a team or its messages
changed (`team_changed`, `team_messages_changed`). These are routes the Swift app calls already; none changes.

Pairing. Without a pairing the app shows `pair <code>`, a one-time code of 16 random bytes, and makes the rendezvous box
of the code on the relay (`docs/relay-transport.md`, "Pairing code from the iPhone"). The person sends that line to
Coconut on the Mac, whose agent runs `coconut pair <code>`, which seals a setup into the box. The app opens it, pairs
with Noise IKpsk2 and `POST /v1/pair` (device name "Coconut on Exact"), and keeps the Mac's route and key, its own key,
the device token and the relay's client token in the Keychain (`secret.keep coconut-pairing`). A link of the Mac
(`coconut://pair/...`) would open the Swift app, so the Exact app takes the code. "Try the demo" shows the fixture
instead.

The screen copies the welcome screen of Fitness (measured, exact-look/metrics.md): the heading "Pair with your Mac" on
the left in Title 1 medium, then three rows of a symbol in the label colour and a medium title: "Open Coconut on your Mac"
with "Start a conversation with Coconut. For a team's Mac, send the command to the person who runs it."; "Send this command" with the command in a cell (monospaced, one line at the
usual sizes; a tap on the cell copies it and shows "Copied" in its place for two seconds); "This iPhone connects" with
the live state ("Waiting for your Mac…" with the spinner, "This code ended.", or what went wrong with its cause). At
the bottom one primary button, "Copy the command" ("New code" once a code ended and no new one came, "Try again" when
the iPhone could not make a code), and the plain "Try the demo". A code that ends gets a new one by itself. The pairing
code is a resource keyed by the launch, so a code of an earlier launch, which the Mac no longer waits for, never
shows. The rows scroll on a small iPhone and at the largest text sizes; the buttons stay.

Connection. Exact's sockets send no headers, so the relay gives a socket ticket for the client token
(`POST /v1/tunnels/<route>/client-ticket`, one use, 60 seconds) and the app opens `/client?ticket=`. A round is one
socket: `prepare` gets the ticket, `socket` is the stream resource, and `sync` does the handshake and the reads. The
socket's mapper only queues bytes and wakes the answer that waits; the handshake and the frames run in answers that
`await scheduler.yield()` between steps. A waiting answer goes on only when another answer is asked, so `deliver` is
asked for each event of the socket. An answer may send on the socket only in its own turns, which Exact restores after
an `await`: chain requests with `await`, never with a plain `.then`.

Reads. The first read is the whole state, `GET /v1/state` (recent, gzip: about 150 KB on the wire for 620 KB of
state). Each read after it is `GET /v1/updates?after=<cursor>&wait=20` (`X-Coconut-Updates: 4`, as the Swift app
sends it): the Mac holds it until something changes or 20 seconds pass, and the app merges what changed into the state
it keeps, as `StateUpdates.applying` does (bots whole, tasks, messages, cards and files by id, the removed ones out, or a
whole state in `reset` when the Mac cannot list the changes, for example after a new chat). The next read starts as the
last one ends. The state outlives a round: the first read of a
new socket asks only for the changes since its cursor, without waiting, so a round after a failure clears the banner
at once. A round whose socket closed or whose read failed gives way to a new one after 15 seconds. No read is asked
again while it runs, which would let it go with its timeout, and none starts while an update waits. A socket that ends
after its round read the Mac is no fault: iOS ends it while the app is in the background, and the network or the relay
can end it at any time. The next round then starts at once (`retryingNow`, at most once in 10 seconds, else after 3),
and Home shows no banner meanwhile, as the Swift app shows a lost connection as connecting (`TunnelConnection.State`);
a revoked pairing, a socket that the relay refuses and a round that fails after it still say why. On build 35 each
return to the app showed "The connection to your Mac ended." for several seconds (#599).

Requests side by side. `tunnel.ts` sends each request as its own stream, as the Swift app does, so a Send or an answer
goes while a read of updates waits on the Mac. Both keys number their messages, so one answer at a time seals and one
reads: the reader opens the next message and hands its frame to the request of its stream. Each request waits for
each frame for its own time, 20 seconds, or 45 for a read of updates; one that runs out sends CANCEL and fails alone,
and an ended socket fails them all. A write no longer asks for a read after it: the change it makes ends the read that
waits.

Answers that Exact stops. Every answer shares the one session, and Exact can stop an answer on its way: a newer send
of a mutation that keeps the newest reply, or a resource asked again, lets the answer in flight go, whose pauses then
fail and whose sends throw, and the runner takes back what a turn sent when that turn went over its 100 ms. Nonces count
up strictly, and the Mac closes a session at a skipped one. Until build 19's second update, a write let go beside the
read of updates sealed its CANCEL, which took a nonce and never left, and a reader let go dropped a message it had
taken: either way the Mac closed the session, and every write until the next round, 15 seconds later, said "Your Mac
is not connected." That fits #575, where each `/model` and `/effort` on a phone said so and the connection went on and
off. Now a message is sealed on a copy of the send cipher and the session moves on only once it went, in a turn of its
own after the work that made it; a reader let go puts its message back for the next one, and only a message that does
not open ends the session; the writes are `queue` mutations, so a second tap waits for the first; a write waits up to
25 seconds for the next round instead of failing at once; and a round whose session read the Mac gives way to the next
after 3 seconds (`live.quick`), not 15. A page of updates no longer sorts every message of the Mac, and `fromSnapshot`
groups the messages by chat in one pass: a page of 900 messages took 0.8 ms under bun, against 1.6 ms on main, which a
phone without a JIT pays several times over on its main thread.

What a chat of the Mac does here: its messages, cards and files, the working line, Send with words and files, answers
to cards, Stop and read marks, and `/model` and `/effort`. Those two send `PUT /v1/settings/model` (model,
provider and effort, as `ModelOverride`), which changes the model of every chat of the Mac, and take the catalog of its
answer. The app reads the catalog and the chats that have a model of their own from `GET /v1/state/settings` with the
first state, again when an update says the settings changed (or brings a whole state), and at most once a minute, as
the Swift app does; the working line names the model of the chat. A Mac that refuses a model says why in the chat. It
does not make projects (they are fixed), show team chats, or get push yet.

Attachments. The plus of the composer offers Attach file and Photo library, Exact's pickers, which copy each file into
`app:/tmp/picked`. Send shows the message at once (`queueMessage`), with a row for each file, and then sends it
(`sendMessage`): each file goes up with `POST /v1/attachments` (the agent, the name and the bytes in base64, with its own
idempotency key, as `AppStore.uploadAttachment`), and the message names them in `attachment_ids`. Files alone go with
the text `[attachment]`, which the chat does not show (`AttachmentOnly`). A file of the file picker goes as it is, from
1 byte to 4 MB. A photo goes as `FileFit` sends it in an agent chat: as it is when it fits 2400 pixels and 4 MB and is
no HEIC or HEIF image, a GIF always, and any other photo as a JPEG of at most 2400 pixels and 4 MB at quality 0.8
(`storage.fs.compressImage` into `app:/tmp/upload`, removed after its upload). Exact lets one answer send 1 MiB on a
socket in all its turns (`socket answer exceeds 1 MiB`), and a message and its files go in one answer, so the files of
a message take about 750 KB in all, as base64 in frames: a photo becomes a JPEG that fits what the message leaves, and
files that do not fit stop the message before anything goes, with "The files of one message can take about 750 KB in
this app." Before that limit was known, a larger upload failed in the middle and broke the session. Sending a file in
parts over more answers would lift it. The base64 goes straight into the bytes
of the body, part by part with a pause between, so a file of 4 MB makes no string of 5.6 MB. The rows of a message
stay (`outgoing`) while new states of the Mac come, until a state shows it. The Mac answers a message with its task,
not the message, so a state shows it when it holds a message of the person with that text and an id that the chat did
not have at Send; a state that comes before the answer of the send does too, so no row shows twice. A send that went
and that two states do not show goes with the third. A send that fails says why under its rows until the next send of
the chat. Reading the files needs the grants `fs.read app:/tmp/picked`, `fs.read
app:/tmp/upload` and `fs.write app:/tmp/upload`, so attachments need a new binary: build 5 keeps its last update.

Cache. The phone keeps the last state of the Mac in SQLite (`app:/data/coconut.db`, one row of the table `snapshot`:
the route of the Mac and its state as JSON), as the Swift app keeps `snapshot.json`. The first `sync` of a launch with
a pairing reads it before the socket opens (three times in all while the storage does not answer), so Home and the
chats show at once, also without the Mac, with "Connecting to <Mac>…" or the reason that the relay or the Mac does not
answer until it does (a ticket of the relay that fails says why with the next answer of `sync`). Sends then fail with
that reason. The first read of the launch still takes the whole state, which replaces the kept one, so a kept state
never grows with the updates of earlier launches; the Swift app goes on from the kept cursor instead. While changes
stream, the state is written at most every 10 seconds of the Mac's clock, because a data module reads no clock, and a
read that brings no change writes what is left. The first write for another Mac removes the state of the last one, and
a phone that is no longer paired removes it with the pairing, with the opened team files and the photos. Limit: a
download of a file or a photo that ends after the unpairing writes its file again. An open database locks its file, so the uses of the cache
wait for each other. The grant `sqlite.open app:/data/coconut.db` needs a new binary, as the grants of attachments do.

Checked. Every primitive of `crypto.ts` against `node:crypto` with random inputs (SHA-256 and HMAC at every length to
200 bytes and beyond, HKDF, ChaCha20-Poly1305 both ways and a changed byte, X25519 keys and secrets), the test vector of
the rendezvous box, a version 3 link, and a rekey. `tunnel.ts` under bun against the live relay and this Mac: box,
`coconut pair`, IKpsk2, pairing, IK, the state. The web build of the app (`bun exact.mjs web`) in Chromium against the
live relay: the code, the pairing, Home with the Mac's 17 chats, a chat, and a launch again with the kept pairing.
Chromium ran without web security for that check, because the relay sends no CORS headers. Not checked: a phone,
whose harness may be slower than this Mac (without a JIT, here: an X25519 in 17 ms, a 60 KB frame in 17 ms), and Send,
answers and Stop against the Mac, which would have written in the person's chats.

The requests side by side, under bun against a Mac in memory with real ciphers, so a message opened out of order fails:
a write answered while a read of updates waits, two answers of 1.5 MB at once with their window grants, a write and a
reader that each run out of time alone (the write sends CANCEL), an ended socket that fails every request, a ping, an
upload of 2.5 MB beside a read, and eight requests at once. The merge of updates against the service of main in
fixture mode (an empty data folder, no relay): a state, then a new chat and its turn read as updates (one page was a
`reset`), gave the same messages, bots, cards, files, task statuses and chats as a fresh state. Not checked: the reads
in Exact itself, on the web host or a phone (the disk had 7.4 GB free), and the socket of the relay.

The answers that Exact stops, under bun against a Mac in memory with real ciphers that closes a session at a message
that does not open, each request an answer of its own (AsyncLocalStorage keeps whose turn runs after an await, as
Exact's async helper does), whose pauses reject and whose sends throw once it is let go: a reader let go before the Mac
answers, a write let go while it waits beside the read of updates, and a message let go while it opens. On main the
request after each failed ("A message from the Mac did not decrypt.", "The connection to your Mac ended.") and the Mac
closed the session at a skipped nonce, or the session broke; with the fix each request after them went and the Mac kept
the session. Also under bun: a page of 900 messages shows the same chats as on main, a write that finds no connection
goes once the next one opens, and the files of a message stay within 1 MiB (two files of 700 KB in all go, 900 KB stop
before anything goes, a HEIC photo becomes a JPEG that fits beside a file). Not checked: Exact's runner itself (its
let-go answers and overruns on a phone), the quick round of `retryingSoon`, and the limit of 1 MiB on a device.

`/model` and `/effort` under bun against the fixture: a slash alone offers both, `/m` completes to `/model `, the models
and the efforts of the model list with a mark on the one in use, a name filters them, a model brings its own default
effort, an effort the model lacks is refused, and the working line names the new model. Checked by reading: the body
of `PUT /v1/settings/model` against `Service._model_override` and the Swift `ModelOverride`, and the catalog against
`ModelCatalog`. Not checked: the route on a Mac, because the service in fixture mode has no catalog and the person's
Mac would have changed the model of every chat.

Attachments under bun against the service of main in fixture mode, with a stand-in of the tunnel that sends each
request to it and a storage in memory: the body is JSON whose base64 is the file at every length around a part, words
and a PDF of 1.5 MB show at once and keep their rows while a new state comes, the Mac keeps the same bytes, files alone
go with the hidden marker, a HEIC photo of 4032 pixels goes as a JPEG through `compressImage` with 2400 pixels, 4 MB and
0.8 and its copy goes away, a JPEG of 1200 pixels and a GIF of 3000 go as they are, a file over 4 MB and 21 files do not
go and the chat says why, the rows stay until a state shows the message, a state that comes before the answer of the
send shows it once, a send that states do not show goes with the third, and the demo names the files. Not checked:
Exact's pickers and `compressImage` on a phone,
and the time an upload of 4 MB takes there (base64, ChaCha20-Poly1305 in TypeScript, the relay).

The cache under bun against the service of main in fixture mode, with bun:sqlite in place of Exact's SQLite and its
lock (a second open fails while one is open): the first state is kept for the route of the pairing, a change within 10
seconds of the last write waits and a read with no change writes it, a launch without the Mac shows the kept chats at
once with Connecting and a chat with its messages and times, a Mac that does not answer keeps them with its reason,
the first read when the Mac answers is the whole state and Connecting goes, another Mac shows nothing of the first and
its first state replaces the row, a phone that is no longer paired keeps no state, a damaged row shows nothing, a read
of the cache that fails is tried again, and no use of the database met another. Not checked: Exact's SQLite on a phone, and the time the JSON of a real state takes
there (620 KB for this Mac's, against 2 KB in the fixture).

On a phone. Gianfranco installed build 0.1.0 (5) from AppDrop on his iPhone on 2026-11-19 and reported the steps of
issue #573 (the pairing, his chats, a chat, Send, a card, Stop and a relaunch) as done. AppDrop's sign-in to Apple
failed twice before that with "Couldn't sign in to Apple", and an app-specific password got the install through. The
first update of that build's stream titles the list of Home Chats, as the Swift app does; it checks that updates reach
a phone. It reached his iPhone, but the title read Chats only after he quit the app and opened it again. An update
that carries `app.ts` applies only when no request runs, and the 15-second read was asked again whether or not the
last one had ended: asking again lets the last read go with its timeout, so a socket that died while the phone was in
the background kept a read running for good, and the update waited for the next launch. Now `syncing` starts no read
while one runs or while an update waits (`exactDelivery().staged`), and the number of the running update is part of
the round, so the new data module of an applied update opens its own socket instead of waiting on the old one's.
Gianfranco loaded that fix with two launches. The next visible update, the tabs Working and Idle under the title
(7fa2af5), applied while the app stayed open: the tabs showed up in the first minute, without a relaunch or a switch
to another app, and his chats and the pairing stayed. That ended the check of build 5 on a phone (#573, closed).

Build 0.1.0 (19), built by the workflow on 2026-11-19, adds the grants of attachments and the cache, so it is a new
binary with a stream of its own (`e06cea81`), whose first update carries main at f7d0ad1. Build 5 cannot take a module
with those grants and keeps its last update (f434da9: the reads of updates, `/model` and `/effort`). Build 19 is on the
AppDrop link, and its check on a phone is #575: the install over build 5, a photo and a file, `/model` and `/effort`,
and a launch in Airplane Mode.

Gianfranco installed build 19 over build 5 on 2026-11-20. A photo and a file with words reached his agent, and a
launch in Airplane Mode showed his last chats with the reason at the top. `/model` and `/effort` listed his Mac's models
and efforts with the mark on the one in use, but each choice said "The model did not change: Your Mac is not
connected.", the connection went on and off, and the app dropped frames while he moved around in it. The cause was the
one of "Answers that Exact stops" under Live data, as far as a check without a phone shows (a check under bun makes
the same failures on main), and its fix is the next update of the stream; the frames dropped are the data module's work
on the main thread (placement `main`, which a worker cannot replace, because a worker has no socket to send on), of
which the reads of a page now do less.

That fix reached his iPhone as the second update of the stream (seq 2), and on 2026-11-20 a model he chose with
`/model` took effect on his Mac. The menu then stayed open, with the mark on the old model, until he started the app
again. A resource whose `when` turns false keeps the answer it showed (Exact's `when`, and its test
`closing_lets_go_of_the_request_and_keeps_the_value`), and the menu showed whenever `slash` had rows: a chosen model
empties the box, which closed the gate of `slash` and left its rows on the screen, and Send would then have run their
first row in place of sending the words. Now the menu and Send read the rows only while the draft starts with a slash,
an empty draft asks `suggest` once more, which empties them, and a model or an effort that the Mac took asks the menu
again, so a `/model` typed before the Mac answered moves its mark. It went out the same day as seq 3. Checked by
reading, against Exact's rules and tests of `when` and `current`; not checked: the menu itself in Exact, on a phone or
the web host.

Gianfranco did not report on seq 3 before #575 closed on 2026-11-24, which ended the check of build 19 on a phone. Not
checked there: the menu after a pick, and whether the app still drops frames.

### The Decisions call

`POST /v1/decide` says what one sentence of the bar wants: answer the open card, open a place, change the layout, edit
the open page, or ask the agent (`backend/coconut/decide.py`, a port of `exact/proto/route.mjs` of the branch
`proto-live-layout`). The full service serves it to a paired device, and a team-only service to the phone of a member
(`team_phones.py`). One model call with no tools answers it; it is no agent turn, because the app needs it in under a
second. The route reads only the request and the settings file, so a phone member sends only their own context.

The request has strings only, and the app sends its own data. The context has at most 32 KiB.

- `sentence`: the words, 1 to 1,000 characters.
- `screen`: what the person looks at, for example `the Inbox` or `a page`.
- `card`: one line `ref<TAB>topic<TAB>title` of the open card, or empty.
- `options`: one line for each option of the card: `id<TAB>label<TAB>detail<TAB>recommended` (the last field is empty
  or `recommended`).
- `go`: one line for each place: `kind<TAB>id<TAB>name`, where `kind` is `pin`, `page` or `chat`.
- `peek`: true at a pause in typing. The route ignores it.

The answer (200):

- `action`: `answer`, `open`, `layout`, `edit`, `ask` or `choose` (show the list).
- `reason`: why the list shows: `unsure`, `care` (the sentence moves money or sends something), `error`, or empty.
- `intent`, `option` (an option ID or `none`), `target`, `targetKind` and `targetName` (the place to open).
- `element`, `operation` and `color`: the change of the layout (the ids of `exact/proto/layout-map.ts`).
- `scores`: `intent`, `option`, `target`, `layout` and `care`, each from 0 to 1.
- `ms`: the time of the model call. `error`: empty, or why the model gave no answer. With an error the answer has only
  `action` (`choose`), `reason` (`error`), `ms` and `error`, and the app uses its own match. The service gives this
  answer when the model takes more than 2 seconds for the whole call, answers with a redirect or an HTTP error, or
  answers an option of no card, or a card answer without a valid care score. A layout change that the app cannot
  apply (an operation of another element, `recolor` without a known color) gives `choose` with `reason` `unsure`.

The instructions to the model are fixed. The screen, the card and the places go to the model as JSON data in a
message of their own, because a shared page title is text of another person.

On a team-only Mac, the route answers 409 while the team of the phone is not active.

Other answers: 503 when the Mac has no settings file, 400 for a bad request, 401 for a caller that is not paired.

```json
{"sentence": "open the revenue", "screen": "the Inbox", "card": "", "options": "",
 "go": "pin\tpreview-week\tRevenue this week\nchat\trefunds\tFriday refunds sent twice", "peek": false}
{"intent": "open", "option": "none", "target": "preview-week", "targetKind": "pin", "targetName": "Revenue this week",
 "element": "none", "operation": "none", "color": "none", "reason": "",
 "scores": {"intent": 0.97, "option": 0.0, "target": 0.93, "layout": 0.02, "care": 0.01}, "action": "open", "ms": 312,
 "error": ""}
```

The provider is a setting of the Mac: `<data>/connections/decide.json`, mode 0600, with `url` (an `https` endpoint that
takes the request of `decide.body_of` and answers `answers` and `usage`), `model`, and `key` or `key_file` (a path to a
file with the key, also mode 0600). The code has no default provider. To put a key there without showing it:

```sh
read -rs KEY && umask 077 && mkdir -p "<data>/connections" && printf '{"url": "%s", "model": "%s", "key": "%s"}\n' "<url>" "<model>" "$KEY" \
  > "<data>/connections/decide.json"; unset KEY
```

Each call with tokens writes one row of `turn_usage` under the agent `decide`, so Spend counts it. A team-only service
has no usage record, so it keeps nothing of a call. The key is in no log, answer or error.

## One bar

The one bar is a second layout of the app for one agent and one person: no tab bar, a Home, the pages, and one field at
the foot of every screen. It is the prototype of the branch `proto-live-layout` (the canvas "Coconut: one bar" v5,
accepted 2026-12-03), with live data in place of the prototype's own model calls. It is off until a person turns it on
(from 2026-12-04 11:15 to the return of the tabs it was the only layout).

Turn it on with the switch One bar in Settings, the first section under the Mac's row (the person button at the top
left of Grow, Support, Ship and Chat, then one tap). Turn it off with Show the tab bar in the plus menu of the bar, which
every screen of the one bar has, with the same switch in Settings (the space menu of Home), or with a sentence in the
bar such as "show the tab bar". Each is one write of the field `oneBar` of `layout.json` (version 2), and needs no
agent. The tabs stay in the file, so they come back as they were. The demo keeps the field on the phone. A `oneBar`
of a file of version 1 does nothing: the person chooses the one bar again, once.

The agent of the bar is the agent of the person's team: the first team agent of the Mac (`home.people`, the team
agents of `GET /v1/team/rooms`). A Mac with no team gives the person's main agent. No name is in the code.

What each part does:

- Home, as Health's Summary: no title (the owner wants the room, 2026-12-04), so Needs you starts 8 points under the
  status bar. A wash of one hue fades into the gray ground by a third of the screen, and covers the status bar so no
  line of the list reads through the clock. With no card, a gray line "Nothing needs you" stands where Needs you would
  be. Needs you is the cards of Inbox (`inboxItems`), each a row of the list. A row shows the question in body medium,
  up to three lines, with the age of its conversation and a chevron in gray on its first line, and no answer and no
  button. The name of the agent that asks shows above the question in footnote gray only when the questions come
  from more than one agent (`manyAskers`). Why the Mac refused the last answer shows in red under it. A tap on a row
  opens the question as a page (below). After an answer, Home shows the line "✓ <answer>" for 10 seconds, with Undo
  while a tapped answer waits (`inboxPick`, then `answerCard` after 10 seconds; `undoAnswer`). Undo brings the row
  back. The demo answers at once, as before, so it has no Undo.
- The page of a question (`card`, `/card/<card>`): the question as the title of a page (title 1), who asks and its
  age, then what the full card shows in its order: the earlier card, the sources and the size of a pull request, the
  context whole, the risk, the pictures, the drafts and the error. The options come last: each a row of one list
  with its whole explanation, task and risk, or two equal capsules for exactly two short options with no more. The
  bar says "Answer or reply". Its words follow the Decisions call (below): an option that words may choose answers;
  another option says "Read the card, then tap your choice there."; other words go as the reply to this question
  (a team agent's card through `startChat` and `questionOf`, another card through `replyCard`). The question is the
  one of the route at Send (`sendPlace`), never a shared state. Words with files go to the question's conversation as
  a reply to the card, as in that conversation, and the question stays. After an answer, the page goes back to Home.
  A reply that the Mac refused keeps the page, with its reason in red. A question that closes while its page is
  open (another device, the agent) leaves one line, "This question closed.", and Back. With one bar, a tap on a
  notification of a question (`card=` in its location) opens this page in place of the chat (`tapCard`). In progress is the conversations whose agent runs a turn now (`step > 0`),
  each a card of one line, as Health's highlights; Show All opens Recent.
- The bar: a round plus (Photo library, Attach file), the field "Ask <agent>" ("Reply to <agent>" in the conversation)
  and Send. Each is a piece of glass that floats over the screen, as in Messages: no band behind it, and the screen
  shows under and around it to the foot of the screen. A colour says one thing only: blue is a tap, red a danger, green
  done. Over the field: the pins (the pages pinned in the Library, All pages, Recent) while the field is in use and
  empty; Thinking while the app decides; one line of what happened, with Undo after a change of the layout.
- Words alone on Home, a page, the page of a question, All pages or Recent go first to the one Decisions call (below). Words in the
  conversation, and words with files, go to the agent at once. A team agent takes files only where its Mac says so
  (`direct_files`, at most 4 in one message, `home.teamFiles`); elsewhere the bar says so and keeps the words.
- The conversation (`ask`): the words go to the agent's one-to-one chat by the path of a chat's Send (`queueMessage`,
  then `sendMessage`). Before the first question, `askMark` takes the time of the chat's newest message, and the
  conversation shows the texts that come after it: the person's words in a gray capsule, the agent's answer in
  plain text with no name: one agent writes there. A whole conversation names who writes only when more than one other
  party writes. Thinking shows while the words go, while the agent's turn runs (`turn.running`; a team agent's
  typing sign), and until an answer follows the person's last words, for at most five minutes. A card, a file or a page
  of the agent gives a link to the whole conversation. The demo's agent answers after 1.5 seconds that it is the demo
  (`demoAnswer`).
- A page: the page to the foot of the screen, with the bar over it. Words there name the page to the agent, as Ask
  Coconut does (`aboutLine`). The page's own bottom room decides whether its last line can scroll clear of the bar.
- The About pill: while the field has focus on a page or on the page of a question, one pill floats over the field,
  centred as the notice, on the surface and in the words of the bar's notice (`BarNote`), with the line of Ask Coconut
  in it (`AboutLine`, `pill`):
  "About: <title>" on one line with an ellipsis, and an x with a 44-point tap area. Top to bottom: the pill, the
  notice line (with its Undo) or Thinking, the field. Home, Recent and a conversation show none, so the pill never
  meets the pins. With the pill, words go as before: the page names itself, and on a question they answer or reply
  to it. The x (`aboutOffAt`, the route entry of that visit) makes the words generic, as from Home: no page, no
  question, the field says "Ask <agent>", and the options of a question still work by tap. A new visit of the
  screen brings the pill back; nothing is stored.
- All pages: the pages of the Library, the pinned ones first. Recent: the newest 20 conversations, and nothing else.
  A conversation row copies the Messages list: a blue dot in the left padding when it is unread, the name in body
  medium with the time and a chevron, and up to two gray lines of the last message. The agent's face shows only when
  the person has more than one agent (`ChatLine`). Search results and the Chats tab with one bar off keep their rows.
- A swipe right goes back, as on every stack screen.

### Type and grid

The app has two weights, regular (400) and medium (500), and one type scale: footnote 13, subheadline 15, body 17,
title 3 20, title 1 28 and large title 34 (the Exact roles, so Dynamic Type still counts). A heading of a native bar
names medium too, because UIKit draws its titles semibold or bold. Space comes from one scale: 4, 8, 12, 16, 24, 32.
Three vertical lines hold on every screen of the one bar: the screen margin (16 points: the large title, the edge of
a card, the pins, the plus of the bar), the card text edge (16 points inside a card or a row) and,
on the right, the same two lines (the field of the bar on the margin; a section title, Show All, a time and a chevron
on the card text edge, as Health). A card and a row are round at 22, a capsule is round at half its height. A card of
Home is as high as its words, with 16 points inside; only a row someone taps keeps 44 points at least. 4 points
separate two lines of one card or row, 12 separate two cards and 32 come before a section title, 8 after it.

Dark mode of the one bar and the page kit (2026-12-04, after Superhuman's "How to design delightful dark themes"):
three levels, and a nearer surface is never darker than the one behind it. The ground is #0f0f11, not pure black; a
card, a list and a tile are #1c1c1e; the bar, a pin, a menu, a capsule in a card and the person's bubble are raised
(#2c2c2e, or glass over it). The words are white at 90% and the gray words white at 65%. A large colour fill is deeper
than the iOS colour with the same hue (the Send fill #0a6fe0, the green of done #1f9a42); blue words take the iOS blue
of increased contrast (#409cff), so they keep 5:1 or more on the raised level. The tokens are in `parts.contract`
(`ground`, `cardFill`, `raised`, `primary`, `quiet`, `tint`, `tintFill`, `done`) and in `page.css`.

### The one Decisions call: what the app does

The words go to `POST /v1/decide` of the paired Mac through the tunnel, as every other route (`decideWords` in
`app.ts`). The section "The Decisions call" gives the request and the answer. The app sends `peek` false. Words over
1,000 characters, or a context over 32 KiB, go to the agent with no call.

What the app does with each answer:

| Answer | The app |
|---|---|
| `answer` with an option | Answers the card that it sent, as a tap on its option does (Undo for 10 seconds). The card is the question of the page on top (`card`); Home, a page, Recent and All pages send none. An option with a task, a draft card, or a card whose revision changed during the call is not answered: the page stays and the person chooses there. |
| `choose` `care` | Keeps the page of the question and says "This moves money or sends a message. Choose it on the card." The words do not go. |
| `open` | Opens the page (`pin`, `page`) or the conversation (`chat`) |
| `layout` | Changes the layout for the parts that the one bar has: `tab_bar` hide or show (the one bar on or off), `text_size` bigger or smaller (the field `text`: smaller, bigger or biggest), `reset_all` (the normal text). It writes the file with `PUT /v1/arrangement` and changes only its own field of the file as the Mac has it just before (a size step counts from that file), so the other fields of `layout.json` stay. When the Mac does not answer that read, or answers that it cannot read its file (`error`), nothing changes, and the bar says so. A file that the Mac cannot read never gets a starting layout over it. Undo changes that one field back, and only while it holds what the phone wrote. Limit: an agent's edit between that read and the write is lost; there is no conflict check. A Mac for a team only (503 `team_only`) keeps no layout: the phone keeps it, and with no copy yet starts with the one bar on. It says "Changed your layout" with Undo for 10 seconds, and otherwise says that the one bar cannot change that part yet. |
| `ask`, `edit`, `choose` `unsure` | The words go to the agent, as in the conversation |
| `choose` `error` (the model gave nothing) | The app's own match: the keyword matcher of `layout-map.ts` for a layout change, else the words go to the agent |
| 401, 404, 503, any other failure, or no answer in 2.5 seconds | The words go to the agent |

The demo decides on the phone, with no Mac: the keyword matcher of `layout-map.ts`, then an option whose label the
words hold, then (not for a question) a place whose name holds a word of four letters or more, else the agent.

What the prototype did that the one bar does not do: an answer that a model wrote into the page of the conversation
(figures and a card of its own, `answer.mjs`); an edit of a page by a sentence with Undo; the look of a page by a
sentence (it needed `page_index.py` and the Library's `page.css`); the rows that typing showed (the `peek` call); the
spaces and their menu. A question and an edit of a page go to the agent, which does that work in its conversation.

## What was checked, and what was not

Checked by running. `app.ts` under bun against the fixture: every answer is exactly its declared shape, the sources
and their argument counts are the ones `app.contract` calls, and the behaviour holds (a red mark on the row of the first agent, seven
chats with the two unread ones first and then the newest, a muted unread chat of a state of the Mac with no badge
among the read ones, a message starts a chat, a second one waits for the next turn, Stop, an answered card, model and
effort, a new project takes its letter). The check is a scratch script, not in the repository, which has no tests.

Checked by reading. The contract files against the tables of Exact (`kernel/tables/schema.json`: attributes, roles,
fonts, colours, button styles, symbols) and against idioms taken from its patterns and apps.

Built. Exact Build compiled the app on 2026-11-17 (build `166a3e29`): a 19.4 MB IPA, published with AppDrop from the
Mac that holds the update key (`npx appdrop links` there prints it). The first upload failed in the bake with 19
errors, because Exact Build compiles with the newest snapshot of its catalog, not the commit sent as `exact`. See Gaps.

Phase 2, 2026-11-24. `app.ts` under bun (scratch scripts again): the demo's chats, and a hand-made state of the Mac
with each kind of row (photos of one agent grouped, a new day and the New line, a draft card with its earlier choice,
a merge card, a failed card, background processes, a Library page, an attached image, a message from another agent,
quotes) and the rows a chat leaves out; a choice with Undo, a second choice refused, and a choice that cannot reach the
Mac, which says why after the Undo and the 25 seconds that a write waits for a connection; and the photos of a chat
from a stand-in tunnel and file system (the newest first, one per answer, a refused file, a copy kept from an earlier
launch found without a download). The Contract compiles with the pinned Exact, and `app.ts` passes `tsc --strict`.
The local web host showed the demo at 390 by 844 points, light and dark: the day pill, the New line, a photo row and the
viewer, the draft card with Send and Discard, a card with its source, risk, preview and recommended option, its receipt
after a choice, a background process opened, and, with a temporary edit of the demo, the Undo row, a photo that loads
and options that wait for a preview.

Search, 2026-11-26. `app.ts` under bun against the fixture: "payout" finds the chat Payouts, its two cards and four
messages, newest first, the second message of Payouts without its name; "PÁYOUT" and "ｐａｙｏｕｔ" find the same; a
lone accent, spaces and a word that no text has find nothing. Against the service of this repository in fixture mode,
through a stand-in tunnel: the hits of the Mac and of the phone merge without a copy, Markdown leaves only its words, a
message that the phone does not hold comes from the Mac, and a hit in a chat that the phone does not show stays out.
The local web host at 390 by 844 points, light and dark: the field under the title, the three groups with the words in
bold, No Results, the box that leaves while the field has focus and comes back when it is empty, and a message and a
card that open their chat. The Contract compiles with the pinned Exact, and `app.ts` passes `tsc --strict`.
On Gianfranco's iPhone, build 35 showed a blank page for a search (#599). The search, run on Exact's the harness (the
pinned VM for macOS with `harden.js`, on an M1 Pro) over 2,233 messages like this Mac's: up to 59 ms in one turn,
and 364 ms over 6,699 messages with long replies. In turns, the longest turn took 8 and 14 ms, with the same rows as
before in 24 searches (accents, width, Greek, Japanese), and the demo answers the same under bun.

The coconut that waits, 2026-11-26. `loader.contract` writes each Track of `CoconutLoader.swift` as keyframes, with the
y1 and y2 of a key as its `cubic-bezier`. A scratch script played those keyframes against `Juggle.holes` of the Swift
file at 18,400 moments over 92 seconds, three throws that go wide among them: the dots stand at most 0.0006 of a coconut
from Swift's, and the pulse under Reduce Motion at most 0.005 of opacity from Swift's. The web host showed it at 390 by
844 points, light and dark, with a temporary edit of the demo (the photo of Payouts loads, the turn of Support writes):
the tile, the working line, frames paused at chosen times (`document.getAnimations()`), and Chromium's Reduce Motion,
under which the tile shows the still mark that pulses and the working line no coconut. The contract compiles with the 16
warnings of main and no new one, and `app.ts` passes `tsc --strict`.

The queue, 2026-11-26. `app.ts` under bun (a scratch script of 42 cases): the two queued messages of the demo's Support
with their places and menus; a move up and back, the same move asked twice that moves once, an edit (blank words
refused, the first line as the row), Send now (refused for a message that the turn cannot take), Remove (refused for one
that the turn takes), a message queued while the agent works, and Send to a new agent, which makes a chat with the
words and drops the row. The overlay: each change shows at once, a change of another chat or of another resource
changes nothing, and an answered or a refused change shows the Mac's answer. A hand-made state of the Mac: a chat that holds, a queued
message, one that the turn takes with its file (no row of the chat), a send on its way, three in the working line, and
no Send to a new agent in the chat of Coconut. The Contract compiles with the pinned Exact, with four new warnings: three
uses of symbols that the web host does not draw (Gaps), and a time from `performanceNow()` kept in a write, as Send
already keeps one. `app.ts` passes `tsc --strict`.

Edit draft, 2026-11-26. `app.ts` under bun (a scratch script of 18 cases): the demo's draft card of Payouts keeps an
edit and still waits with Send and Discard, and another chat or a blank To or message is refused. Against a hand-made
state of the Mac with a stand-in of the tunnel, Save sends one POST with the revision that the person saw and the
channel as it was, adds a Subject only when one was written, and Send then names the new revision and hash; a refusal
of the Mac (409) answers its words, and a card whose choice waits for its Undo takes no edit. The web host showed it at
390 by 844 points, light and dark: Send, Edit and Discard on the card, the sheet, Save held while To is empty, and the
card with the new message after Save. The Contract compiles with the 20 warnings of main and no new one, and `app.ts`
passes `tsc --strict`. A fix of the same day: Save named the revision of the newest state, not the one that the
sheet opened with, so an edit replaced a draft that the agent changed while the sheet was open. Now Save names the
revision of the open, and the demo refuses in the same way. A scratch script under bun showed it: the demo and a
stand-in Mac refuse a Save after a newer revision, and the newer draft stays. The Contract compiles with the pinned Exact
(`contract build`, built from source) with the 20 warnings of main and no new one, and `app.ts` passes `tsc --strict`
with the generated types. The view path has not run on the web host or a phone.

Answer and dismissal, 2026-11-26. A choice and the X named the revision and the hashes of the newest state of the
Mac at the send, so a choice on a card that the agent changed after the tap or before it approved content that the
person never saw. Now the view passes the revision of the card as it shows, a choice keeps it with the hashes of that
revision until the send, and the X names it too, as `DecisionCard` does. The demo refuses a choice or an X on a card
that changed. A scratch script under bun, against a stand-in Mac that copies the checks of `answer_native` and
`update_inbox`, showed it: on the old code a Send after a change was approved with the new revision and hash; on the
new code it goes with the seen revision, the Mac refuses it (409), the card shows the words, and nothing is approved.
An unchanged card is approved, Undo still sends nothing, and the demo still answers. The held choice is the whole
request of the tap, so a card that lost the option during Undo also gets the refusal of the Mac. Not covered: a card
that another client answered in words during Undo leaves the chat, and the refusal then has no card to show on. The Contract compiles with the 20
warnings of main and no new one, and `app.ts` passes `tsc --strict`. The view path has not run on the web host or a
phone.

Build 35 on a phone, 2026-11-26 (#599). Gianfranco saw "The connection to your Mac ended." for several seconds each
time he opened the app, and at times while he used it, and a message that a search found opened its chat at its end.
`app.ts` under bun (a scratch script of 23 cases, of which main fails 9): a socket that ends after its round read the
Mac leaves Home without a banner, and so do the relay's `mac_offline`, `host_reconnected` and `closed` on such a
session; a revoked pairing, a round that never read the Mac, a read that runs out of time and a socket that the relay
refuses after a quiet error still say why, and the next round that reads clears it. The cards that a search finds, in
the demo and in a hand-made state of the Mac, name the row of their chat that shows them, and each message that it
finds is a row of its chat. The Contract compiles with the 20 warnings of main and no new one, and `app.ts` passes
`tsc --strict`. Not checked: the tasks `retryingNow` and `revealing` and the jump to a row, which run only in Exact
(the web host was not built on the shared Mac), so his phone checks them; and why the socket ended while he used the
app.

The four tabs as the default, 2026-12-04. On the web host's demo at 390x844 (Exact's `agent web`), light, and dark
for Chat, Ship and the sheet of the bar: the app opens on Grow with the tabs Grow, Support, Ship and Chat and no
question; the bar above the tabs says "Ask <agent>"; its sheet shows the agents as capsules; a tap on another one
chooses it with the field still in use; Send closes the sheet, the bar says "Sent to <agent>." with that agent's
letter, and a tap on the line opens the new chat with the words in it; the switch One bar in Settings takes the tab bar
away and shows Home with the space capsule; the space menu opens Settings, which has the switch; plus, then Show the
tab bar, brings the tabs back. A scratch script ran the layout code of
`app.ts` under bun: the owner's file of that day (version 1, Maker's Chats and Pages), a file of version 1 with
`oneBar` and a text size, a file with no version, no file and a file that is no JSON each give the four tabs with the
search under Chat and the one bar off, and keep the text size; a file of version 2 keeps its own tabs. Not checked:
an iPhone and the simulator (this Mac has Xcode 26.6, and Exact at the pinned commit needs the iOS 27.1 SDK), so
UIKit's tab bar and its accessory with this change were not seen; a live Mac, so the capsules with the real projects,
a send to a project through `POST /v1/bots/<agent>/chats`, a file of version 1 read from a Mac, and the write of
`oneBar` into such a file were not run; a Mac for a team only.

Mark as done from a hold, 2026-12-02. On the web host's demo, as Manager in a phone's viewport, light and dark: a
right-click on a to-do of Ship, Grow and Support opens Mark as done and Won't do by the row; each closes the menu,
takes the row away and lowers the badge at once, and Ship with both to-dos closed has no badge. On a fresh Ship, a Won't
do made to fail (a temporary edit, since removed) brings the row back, keeps the badge at 2 and shows "“Decide the
next Discover experiment” is still open. Your Mac is not connected." over the list, gone after 6 seconds. The contract test holds two rows of Ship and closes both. `bun exact.mjs verify`:
the 14 tests pass, the contract has 0 findings, and its 193 problems and the compiler's 18 warnings are main's. Not
checked: UIKit's menu on a phone (Exact's iOS build needs Xcode 27.1, and the shared Mac has 26.6), a close through a
live Mac, and a refusal of the Mac.

Not done:

- Edit draft has not run on a phone or against a Mac: the route was read in `edit_message_draft` (`decision_inbox.py`)
  and checked with a stand-in. On a phone the sheet is a modal with a native bar, where the web host draws Cancel and
  Save at its foot, as it does for New project. The Swift sheet cannot be swiped away while it saves
  (`interactiveDismissDisabled`); here Cancel waits, and a swipe while Save goes is not checked.
- Edit and Delete of a held message use the Mac's queue routes (`/v1/tasks/<id>/queue/…` in `message_queue.py`),
  checked by reading only, and in the demo on the simulator.

- No run on a phone by an agent. A photo from a file of the Mac and an answer to a card on the Mac are checked with
  stand-ins only, until a phone takes the update.
- The web host ran for phase 2, for the search and for the coconut that waits; its toolchain was deleted after
  each.
- The search field of the phone is UIKit's search controller under the large title, and the web host draws a plain
  field. On iOS 26 the field moves over the keyboard with a close button while it has focus (build 35, #599). The
  symbol of a card row draws only on Apple.
- The juggle has not run on iOS. Exact's lowering to Core Animation (`host/apple/src/svg_lower.rs`, `SvgScene.swift`)
  was read for what it uses: a translate in percent resolves against the box, a `step-end` opacity becomes linear keys,
  an iteration count of 0.476 and a delay below zero carry over, and the animations of a list become tracks in its
  order, so the later of two on one property wins while it plays.

Live checks of 2026-11-30. The data module ran in Bun against a local Coconut service with the fixture provider and a
temporary data folder. A dev-only copy of `app.ts` (`exact/.exact/live/make-harness.py`, ignored by git) puts plain HTTP
in place of the relay; `exact/.exact/live/live-check.ts` drives it. Each row is a real answer of the service:

| Part | Proved |
| --- | --- |
| Arrangement | GET and PUT `/v1/arrangement` answer 200; four changes in a row land; "The last tab stays."; the file is `hermes/profiles/coconut/arrangement.json` (now `layout.json`) and is the same after a restart |
| Older Mac | A service of `origin/main` answers 404 to GET and PUT; the app keeps the phone's copy (`old`) and the change |
| Inbox | Later moves the card to the end; Undo restores the order; Dismiss and Undo bring it back as pending; an option is `executed` after the 10 s Undo; Reply in chat with the About line is `replied` |
| Ask Coconut | The send answers with the task id; the first answer line is the agent's text; a hand-off gives "Passed to Lin." and opens Lin's conversation; the task of the hand-off has `source_task_id` and `parent_task_id` of the sent task, and the message has `recipient_bot_ids`; the main conversation shows the hand-off row |
| Delivered and Read | A message sent while a turn works is held ("Delivered"); after Stop it stays "Delivered"; a held message that the next turn takes is "Read" once the agent answers |

A held message needs a turn that takes time, and the fixture answers at once, so that row used a scratch copy of the
service whose fixture turn waits 12 seconds. The hand-off needs an agent named Lin, so the check renamed the Gumroad
project. A page row needs a `document` message, which the fixture does not post, so it is not proved live.

## Build

Exact Build compiles in the cloud and returns the diagnostics of the compiler as JSON. Do not build Exact hosts on the
shared Mac (`bun exact.mjs share`, `ios`, `mac`, `web`, `verify` and `setup` build Rust and Xcode workspaces).

```sh
C=88fa1f1818895e776f6268caa9503b89ddf2e97b
H="Authorization: Bearer $(cat ~/.exact-build-token)"     # never print it, never run with set -x
# -h follows links, and .exact/checkout links to all of Exact, so leave .exact out
tar -czhf /tmp/coconut-exact.tar.gz --exclude ./.exact -C exact .   # 0.2 MiB; app.contract at the root
ID=$(curl -sS -X POST "https://exact.appdrop.app/build?exact=$C" -H "$H" -H 'Content-Type: application/gzip' \
  --data-binary @/tmp/coconut-exact.tar.gz | python3 -c 'import json,sys;print(json.load(sys.stdin)["id"])')
curl -sS "https://exact.appdrop.app/$ID/" -H "$H"          # status, steps with times, diagnostics {file,line,col,id,severity,message}
curl -sS -o Coconut.ipa "https://exact.appdrop.app/$ID.ipa" -H "$H"
npx appdrop Coconut.ipa                                    # prints only the share link; keep the update link private
```

The budget is 15 minutes of worker time an hour, 60 a day, 4 hours a week and 4 builds at once; `GET /usage` shows it.
`base=<id>` reuses the binary of the last successful build of the same app when no native code changed, which Exact Build
says takes about 4 seconds. Fix what `diagnostics` lists and build again.

AppDrop signs each copy with the Apple ID of the person and gives it a bundle id with a suffix. A copy gets no push from
the Coconut server and no app extensions (share, notification service, widgets). TestFlight stays for the real app;
AppDrop is for previews.

### Build for your own phone

A build installed by cable is signed by your own Apple team, so it needs a bundle id of that team. Exact reads the id
only from `app.json` and has no setting for it (a variant only adds a suffix to the id). `scripts/exact-own-id.sh`
puts your id in place of both ids of `app.json`, runs `bun exact.mjs` with your arguments, and puts `app.json` back
after the build, also after a failure or Ctrl-C.

1. In the Apple Developer portal of your team, register an App ID such as `com.example.coconut` with Push
   Notifications and App Attest. The app's grants need both, and a team wildcard profile allows neither.
2. Make a development profile for that App ID that includes your phone, and install it (Xcode does both).
3. Set up Exact as in this file (the pinned commit, `bun exact.mjs setup`).
4. From the repository root, run:
   `COCONUT_EXACT_BUNDLE_ID=com.example.coconut DEVELOPMENT_TEAM=<team id> sh scripts/exact-own-id.sh ios --device --phone "<phone name>" --extensions none --run`.

Do not commit while the build runs: `app.json` holds your id until it ends. A killed shell (`kill -9`) cannot put the
file back; then run `git checkout exact/app.json`.

What follows the id, and what does not:

- Exact derives the App Group, the data folders and the update store from the id. Your build is a second app on the
  phone, with its own data, so pair it again. Over-the-air updates of the TestFlight app (`com.gumroad.coconut`) do not
  reach it.
- The relay refuses the build: its App Attest names your team and id, and `relay/wrangler.toml` admits only
  `com.gumroad.coconut` and `com.gumroad.coconut.exact` of team `APPLE_TEAM_ID`. The app then registers its token with
  the Mac with no relay route (`relayOrDirect` in `exact/push.ts`).
- A Mac sends to a token without a route itself, and only when it has its own APNs key (`scripts/push.py`). The key must
  be of your team, and `--topic` must be your id. A cable build has a development token, so configure the
  `development` environment. Without that key, the Mac keeps the token and queues each notification, and none reaches
  the phone. With a key or topic of another app, Apple refuses each send.
- A Mac has one topic for each environment, so it cannot send directly to two apps of different ids in one
  environment.

The Mac app, since 2026-12-01: `host.macos` is in `app.json`, and `bun exact.mjs mac` builds the same app for a Mac
(checked on a Mac with Xcode 27.0: it opens on the pairing screen, and the demo loads). The workflow `Exact Mac app`
(`.github/workflows/exact-mac.yml`) makes the build to hand out: Exact's `release` signs it with the Developer ID
Application certificate, notarizes and staples it, and the artifact `coconut-exact-mac` holds `Coconut.dmg` and
`Coconut.zip` for `npx appdrop Coconut.dmg`. It is the window only, with the layout of the iPhone: it pairs with the
Coconut of a Mac as the phone does and installs beside the Swift app, which keeps the service, the login items and
the menu bar until phase 5. `deploy.store.macos` is `"A"`, so the Mac app takes the updates of `push` over the air, as
the iPhone app does (Hot reload). The build starts its own stream, and the artifact `coconut-exact-mac-receipt` keeps
its receipt. Native code and a new grant need a new build. Not checked yet on a Mac: the first build with a store and
its first update.

### TestFlight for the Exact app

The workflow `Exact TestFlight` (`.github/workflows/exact-testflight.yml`) builds the iPhone app under
`com.gumroad.coconut` and uploads it to the App Store Connect record of the Swift iPhone app (app 6810507745). It has
not run yet.

- The ids. The app is `com.gumroad.coconut`. Exact derives the others from it: the notification service
  `com.gumroad.coconut.notifications`, the widgets `com.gumroad.coconut.widgets` and the App Group
  `group.com.gumroad.coconut`. While the app has no widget, the build uses neither the widgets id nor the App Group,
  and Exact ignores the widgets profile. `app.json` keeps `com.gumroad.coconut.exact`, and `scripts/exact-own-id.sh` puts
  `COCONUT_EXACT_BUNDLE_ID` in its place for the build only. The Mac build keeps `com.gumroad.coconut.exact`.
- For testers. TestFlight updates the Swift app to the Exact app. Each tester pairs again: the Exact app keeps its
  pairing in its own store, not in the Keychain items of the Swift app. The Swift widgets and the share extension go
  away, because the Exact app has neither.
- Exact signs the IPA itself (`ios --device --archive`, with `EXACT_IDENTITY` and `EXACT_PROFILE`). The cloud signing
  of `testflight.yml` needs an Xcode archive, and Exact makes none. So this job needs its own certificate and profiles.
- The build number is the highest one in App Store Connect plus one (`scripts/testflight.py next-build`), and the
  version is the UTC date, as in `testflight.yml`. Both workflows use the concurrency group `testflight`, so they never
  upload at the same time. After the upload, `appstore.py processed` waits until Apple has processed the build, and
  fails the job when Apple marks it FAILED or INVALID. Only then does the job keep the receipt.
  `EXACT_NON_EXEMPT_ENCRYPTION` is `false`, so App Store Connect asks no export question. The app has its own code
  for X25519, ChaCha20-Poly1305, SHA-256, HMAC and HKDF (`exact/crypto.ts`), and Exact checks updates with Ed25519.
  Each one is a public standard, and no algorithm is proprietary. Apple asks for a document for such an app only
  when it is on the App Store in France, so a TestFlight build is exempt. Before a release on the App Store in
  France, get the French declaration or move that code to CryptoKit, and review this value after each new use of
  cryptography. A yearly self-classification report to the U.S. government is a separate duty of the team.
- The binary starts its own update stream (`EXACT_UPDATE_GENESIS=1`). The artifact `coconut-exact-testflight-receipt`
  keeps its receipt. `push` of `exact-updates.yml` builds with the same id and reads the newest such receipt, so the
  first push after a TestFlight build starts that binary's stream. AppDrop binaries of `com.gumroad.coconut.exact` are
  on other streams, and `push` no longer reaches them.
- A limit of the updates: a new TestFlight binary starts at sequence zero, also when its stream already has a head
  from an earlier `push` (code that changes no native part keeps the compatibility id). The binary can then take that
  older head and run older code than it brought, until the next `push` publishes the current code.
- `xcrun altool --upload-package` uploads the IPA with the App Store Connect API key. The job changes no TestFlight
  group and writes no "What to Test" text.

Before the first run, a person with the Admin role does these steps once. "Code" means that the code shows the need.
"Assumption" means that I did not check it.

1. Developer account: the App IDs of team `66LJACJ2U7`. `com.gumroad.coconut` exists (the Swift app) and needs Push
   Notifications, App Attest and the App Group `group.com.gumroad.coconut`. Code: the grants `device.push` and
   `device.attestation` in `exact/app.ts`, and "Build for your own phone". `com.gumroad.coconut.widgets` exists (the
   Swift widgets) and needs the same App Group. `com.gumroad.coconut.notifications` is new (the Swift notification
   service is `com.gumroad.coconut.notification-service`) and needs the same App Group.
2. Developer account: make an Apple Distribution certificate, and export it with its private key as a `.p12`. Code:
   Exact signs with an identity in a keychain. Assumption: the cloud-managed certificate of `testflight.yml` cannot be
   exported.
3. Developer account: make one App Store profile for each App ID, all with that certificate: "Coconut Exact App
   Store", "Coconut Exact Notifications App Store" and "Coconut Exact Widgets App Store". Make a profile again after a
   change of the capabilities of its App ID. Code: Exact refuses an app profile without `aps-environment` or App
   Attest, and finds the profiles of the extensions in `EXACT_PROFILE_DIR`.
4. App Store Connect: nothing. The record 6810507745 of `com.gumroad.coconut` exists. Code: `altool` uploads to the
   record of the bundle id.
5. App Store Connect: an internal TestFlight group with automatic distribution gets the build. Assumption: the group
   of the Swift app does this.
6. GitHub, environment `mac-release`: add the secrets `IOS_DISTRIBUTION_P12` (the `.p12` in base64) and
   `IOS_DISTRIBUTION_P12_PASSWORD`. Add the three profiles in base64: `EXACT_IOS_PROFILE` holds "Coconut Exact App
   Store", `EXACT_IOS_NOTIFICATIONS_PROFILE` holds "Coconut Exact Notifications App Store", and
   `EXACT_IOS_WIDGETS_PROFILE` holds "Coconut Exact Widgets App Store". The job uses the existing `ASC_KEY_ID`,
   `ASC_ISSUER_ID` and `ASC_KEY_P8`.
7. Relay: nothing. `APP_BUNDLE_IDS` in `relay/wrangler.toml` admits `com.gumroad.coconut`, and the app sends the id of
   the installed binary (`pushSubscription().apple.appId`). The relay already sends to the topic `com.gumroad.coconut`
   for the Swift app.

What such a build has, and what to expect on a phone:

- The notification service. It opens each notification that a Mac seals for the relay, and shows its real title and
  text. A tap opens the conversation at the card or the reply (`navigate`). The workflow fails when the IPA has no
  `PlugIns/ExactNotificationService.appex`.
- No widget. The widget "Needs you" is removed until the pinned Exact keeps no file lock in the App Group: with it,
  iOS ended the app at each suspension (`0xdead10cc`).
- A Mac with a service from before `navigate` in sealed payloads sends none: the alert shows its text, and a tap opens
  the app where it was. The Mac gets the change with its next update.

What does not work yet:

- No Live Activity, no Home Screen widget and no share extension.
- Apple has not checked the IPA: the iPad layout, the privacy manifest and the processing can each refuse the upload.

## Hot reload

The target of Exact is 100 ms from saving an edit to seeing it, on the web host and the simulator. `app.json` sets
`dev.rebuild.typescript` to `save`, which is the default. Three loops exist; only the second was timed (Numbers):

1. Web host (`bun host/web/dev.mjs`, or `bun exact.mjs web`): the fast one. It needs the Rust toolchain and a compile, so
   it needs a machine with 10 GB free. `scripts/agent.mjs` takes screenshots of it.
2. Updates to a phone, over the air: the workflow `Exact updates` (`.github/workflows/exact-updates.yml`). `build`
   makes a release binary with an update store on GitHub's `xcode-27` runner (an IPA in the artifact
   `coconut-exact-ipa`, which goes to AppDrop with `npx appdrop app.ipa --update <link>`) and publishes nothing.
   `push` publishes the Contract, the assets and `app.ts` to every installed binary that can take them, which takes
   them the next time the app comes to the foreground (`deploy.activate` is `immediate`) and no request runs: the app
   starts no read while an update waits, and a launch boots one that could not apply; `check` prints what `push`
   would publish and publishes nothing. A stream is one binary's line of updates (a compatibility id), and the
   compatibility id depends on the app id, so all three actions run with the id of the TestFlight binary. The first push
   after a TestFlight build starts the stream of the new binary from its build receipt (the newest artifact
   `coconut-exact-testflight-receipt`), and later pushes find it on the origin. Its first update reloads the app once,
   as every update does, so the build leaves that to the next push and a first launch can pair undisturbed. A binary
   built before a grant cannot take a module that declares it, so it keeps what it has: since 88fa1f18, Exact's `push`
   leaves a stream that provably needs a new binary as it is (LLP 1156.006.000 D25), so Coconut's patch for that is
   gone. The Mac app keeps the id of `app.json`, so `push` and `check` run a second time with that id and the newest
   `coconut-exact-mac-receipt`, only for macOS streams. CI applies `.github/exact-patches/push-dry-run.patch`, the dry
   run of `check`, and `push-platforms.patch`, which keeps the Mac run from the old AppDrop iPhone streams of that id
   (`EXACT_PUSH_PLATFORMS`); when `EXACT_COMMIT` moves, check
   that it applies.
   Icons: a system symbol and an SVG path icon go over the air. Exact records only whether the app has any icon with
   `fill-rule="evenodd"`, and a binary takes no update that changes this. `assets/icons/tray.svg` and `pages.svg` are
   such icons since build 41, so do not remove the last one. A raster icon that is new or changed needs a new binary.
   The channel is `"appdrop"`, AppDrop's origin for the key. The private key is the secret `EXACT_SIGNING_KEY` of the
   environment `exact-updates`, and on the Mac that made it `~/.config/exact/keys/coconut.pem`; the public half is in
   `app.json`. Exact Build cannot make such a binary: it builds development binaries, which never check the channel
   of `app.json`, and a release build of this Exact needs Xcode 27.1, which this Mac lacks (26.6).
3. Rebuild and `npx appdrop --update`: a build of about 4 seconds with `base`, plus the upload and the install.

## Numbers

Measured on 2026-11-17 with snapshot `exact-2026-11-14T0909Z`:

| Build | Worker time | Wall time | Steps |
|---|---|---|---|
| First successful build | 33.7 s | 86 s with polling and the IPA | cache restore 4.3, cargo 12.8, swift 6.5, package 7.1 |
| Rebuild with `base=<id>`, same code | 6.6 s | 11 s with upload and IPA | |
| A build that fails in the bake | about 7.5 s | 10 to 20 s | free for the first 30 minutes a week |

An update over the air (loop 2), measured on 2026-11-19 with the update that added Working and Idle: 14 minutes from
`gh workflow run` to the publish (the publish itself took 18 s), then it showed on Gianfranco's iPhone within a minute
of opening the app, without a relaunch.

On 2026-12-04 a cold `push` spent 40 s on the checkout of Exact, 533 s on `setup` and 14 minutes on the release build
of push's own tools (`exact-bake` and `exact-js-bake`), before a bake of about 16 s and a publish of about 8 s. Since
then the workflow keeps those in a cache keyed by `EXACT_COMMIT`, the patches, Xcode and Bun, and skips `setup` when
its check passes. Expected for a warm `push`: about 2 minutes from the start of the job to the publish to the phone.
Not measured yet: the first run after a bump of `EXACT_COMMIT` is cold and saves the cache, and the run after it is warm.

On the web host a save reaches the screen in about 3 seconds (the plan rebuilt in 2.6 s, 2026-11-26). Not yet measured:
a `push --watch` update.

## Gaps found

- Exact Build compiles with the newest snapshot of its catalog, and the catalog lags main: on 2026-11-17 it listed main
  of 2026-11-14, and the build status said so in `sdk.note`. That snapshot refuses a Forma token name as a colour
  (`background-color="surface.card"`), and has no `"section"` style for `formatDay` and no `"month-day"` style for
  `formatDate` (`"medium"`, `"month-year"` and `"iso"` only). So the rows write the values of `app.forma` out. The
  binary that takes updates comes from the workflow `Exact updates` with the pinned Exact, which has `"month-day"`,
  so a date older than a week reads "Nov 10" again; an upload to Exact Build fails on it until its catalog is newer.
- Exact Build builds iOS only. The Mac app needs a Mac with Xcode and Rust (`bun exact.mjs mac`).
- Its manual lists `widgets`, `activities`, `intents` and `alarms` as `extensions`. The pinned Exact also has
  `notifications` (`host/apple/extensions.mjs`, `docs/recipes/notification-service-extension.md`) and `share`. Whether
  the cloud build includes them is unverified. The pinned Exact, and Exact's main of 2026-12-03, refuse a Mac build of
  an app that has `modules/apple/notification-service`, also with `--extensions none` (`host/apple/build.mjs`), so
  `exact.mjs` puts that folder in place for iOS only (above).
- The generated `exact/AGENTS.md` tells agents to run `bun exact.mjs share`, which builds natively and locally. On the
  shared Mac use Exact Build. Edits to that file need approval, which did not come, so the note is here.
- `exact/exact.mjs` tries the bun of this Mac (`/opt/homebrew/Cellar/bun/1.4.4`), then the one on the path. Its first
  run links the Exact checkout as `exact/.exact/checkout`: the one `EXACT` names, else `../../exact` beside the
  repository or its main worktree. To point a worktree at another checkout, set `EXACT` for one command.
- `symbol:sf/<name>` draws blank on the web host (a warning). Eleven are used: `cpu`, `brain`, `paperclip`,
  `circle.inset.filled`, `circle.fill` for the mark on a row of Home, `checkmark.circle.fill`, `xmark.circle.fill`, `chevron.down` and `arrow.up` for a
  background process, an Undo and a choice on its way, and `text.line.first.and.arrowtriangle.forward` and
  `arrow.turn.down.right` for the title of the queue and its Send now. The rest are roles, which every host draws:
  Move up and Move down use `send` and `download`, which are `arrow.up` and `arrow.down` on Apple.
- `preview.json` is a copy. An app folder cannot read outside itself, so it must be copied again when the fixture
  changes. The data module reads the fixture's `task_id` links, the phase, detail and `phase_started_at` of a working
  task (else its `updated_at`) and the bots with `chat_of`.
- The picker of the Swift message box (`NewChatBar`) lists the projects, then the agents of the teams that the person
  can write to (Gumclaw), and ends with All projects, and the iPhone shows the box above the tab bar on every tab, with
  a project and a suggestion of its own (`NewChatPlace`, `NewChatSuggestion`). This one lists the projects and ends
  with New project, as asked; the app has no tabs or team chats yet. A message from Home always starts a new chat with
  the project.
- The search of the Swift app also finds to-dos, which this app does not have yet, and it
  loads the older messages of a chat until it holds the message of a hit (`loadOlderMessages`), where this app opens
  the chat at its end; nor does this app have the button to the newest messages after such a jump
  (`conversation-latest`). Its ⌘K on the Mac is not ported.
- The coconut of the working line stays 5 points at every text size, where Swift's grows with the text
  (`@ScaledMetric`). It stands 6 points from the phase, as the phase does from the rest of the line; Swift's row spaces
  its parts by 8. While the agent writes, the line is about 2.8 points taller, as in Swift: the coconut is 22.8 points
  tall.
- Ported: the tabs of the Swift app (`HomeTab`), as the Manager preset (December 2026, below). Ship's rocket is not an
  SF Symbol but the Swift app's own (`rocket.fill` in `ios/Coconut/Symbols.xcassets`, drawn by
  `scripts/rocket-symbol.py`), so Ship keeps `hammer.fill` until the drawing ships as a picture of `exact/assets`.
- Not ported: the slash commands (new, compact, stop, mute, archive, help; model and effort are the Model and Effort of the + menu), mentions, the access menu, link and GitHub previews,
  the schedule of a message, a pasted image in the message box or a composer (`AttachmentPaste`: Paste in the menu of
  the field on an iPhone, Command-V on a Mac), the fifth rule of `Attention.swift` (stale data, which a preview has none of). Of the chat:
  a reply to a card in words (`DecisionReplyComposer`, which the Swift app has in its Inbox), the links of a
  card's sources and its GitHub embeds, View revised proposal, the zoom, swipe and
  share of the photo viewer, and the hold of a photo (copy, reply, reactions). Nor the hold anywhere of the
  Swift iPhone app (`HoldToAsk`), which opens the message box over the screen with a screenshot that rings the finger
  and sends the screenshot, a close-up of the ring and a quote that names the page and what the ring marks. Of the queue (`MessageQueue`):
  Up Arrow in an empty box, which edits the last queued message, the buttons that show on hover on the Mac, drag to
  reorder, the notice when the Mac refuses a change, and a blank chat taken again by Send to a new agent. Also the sections of the
  Swift app's Chats tab (`ChatList.sections`, `ChatList.tree`, `ChatListSection`), in one level with a title over all
  the chats of each (`ChatSectionHeader`) and no number of chats: Working first, with every chat that works or whose
  card waits for the person, then Pinned, which holds every chat that the person pinned with a swipe to the right on
  its row, Unread with every unread chat that is not pinned (`ChatList.unreadSection`), then a section for each
  project, Coconut first, then Team chats, Other agents, Personal at the bottom and the row Archived last
  (`ArchivedChatsRow`). A chat shows once: in Working while it works, else in Pinned, else in Unread until the person
  reads it, as in the Mac sidebar, else in its section (`ChatList.tree`). Archived opens its chats on a page of their
  own (`ChatSectionRoute`), so an archived chat shows only there. The Exact app still lists
  every chat in one list, the unread ones first, archived chats among the others, and its title Agents in place of
  Chats. The rows name a further chat of a project after the project and its own title (`Bot.listName`, from the Mac's
  `chat_of` and `chat_title`), which a section of a project names by its title alone; the Mac sends `project_key`
  (coconut, gumroad, personal) for the order of the sections. Also the buttons at the top right of the Swift app's
  Chats: Mark all as read (`MarkAllReadButton`, a read bubble while a chat is unread), the filter (`ChatsFilterMenu`), whose Unreads shows only Working, Pinned and Unread, and the grid of the agents that work (`ChatGridView`), which the Exact app
  has no deck for. Also the coconut of rows and buttons
  (`CoconutLoader` `.row` and `.button`): the Exact app has none of the rows and buttons that wait with it in Swift yet
  (earlier messages, an invite). Nor the white coconut of Swift's viewer: the Exact viewer opens only a
  photo that has loaded. Nor the microphone of a message box (`Dictation`, `ComposerDictationButton`), which writes
  what the person says into the draft: it needs `@exact/speech-recognition`, its grants `device.microphone` and
  `device.speech-recognition`, and a new binary, as the grants of attachments do. It would be the app's first device
  interface.
- A message of the person with only attachments and no words has no bubble in the chat, so the long press that edits
  or deletes a held message cannot reach it.
- The key of a page is unique only for one agent. When two agents have a page with the same key, "Add a page as a tab"
  takes the first one of the Library.
- A sheet that is open while the phone changes between light and dark keeps its old look until it opens again (seen in
  the simulator with Ask Coconut's sheet).
- The line of Ask Coconut waits 8 seconds for an answer. An answer that comes later shows only in the conversation.
- The hand-off row shows in the conversation of the agent that the Mac marks as Coconut. A main agent that the person
  picks in Settings takes the words of Ask Coconut, but its conversation shows a hand-off as a plain message.
- The pairing code lives in the memory of the data module. An update that applies while a phone pairs reloads the app,
  which then shows a new code, and the Mac seals its setup for the old one; send the new code. Keeping the code in the
  Keychain until the phone pairs would end this.
- When the phone loses the answer to a Send that the Mac took, a second Send of that message can start a second turn.
- The recovery after a failed send follows the last Send of a chat, not each message.
- A change of the text size by the one bar does not change the text of a page that is open.
- With the one bar, a tall bar (several lines, a notice and the pins) can cover the last action of a long page.

## Plan for the rest

The Swift app is 36,371 lines in `ios/Coconut`, 901 in `ios/Tunnel`, 207 in `ios/PushShared` and 4,652 in `mac/Sources`.
Keep it shipping until each phase reaches parity, and keep the bundle id of the Exact app different until the last one.

### December 2026

Sahil's goal (2026-11-26): by December 31 the Exact app replaces both Swift apps, the iPhone app first. Expo's SDK runs
on iOS and Android but not on the Mac, so React Native alone would leave the Mac app in Swift. On 2026-12-01 Sahil moved
the iPhone up: "Let's switch by Dec 16. Or like asap." So the Exact app replaces the Swift iPhone app by December 16,
sooner once its parts are ready, and the Mac keeps December 31.

| Dates | Work |
|---|---|
| Nov 26–30 | Exact from the pin of Nov 17 to main, then a new binary from CI on the phones |
| Dec 1–6 | The rest of phase 2: editing, holding, `BotMentions`, `LiveView` and the chat's part of Not ported; the four tabs of phase 4 |
| Dec 7–12 | Phase 3, the rest of phase 4, and the widgets, the share extension and the notification service of the iPhone |
| Dec 13–16 | Phase 6 for the iPhone: the Exact app under `com.gumroad.coconut` on TestFlight, tried on two phones, then the Swift iPhone app stops shipping |
| Dec 17–31 | Phase 5, the Mac, then its part of phase 6: the Swift Mac app stops shipping |

The tabs (Sahil, 2026-12-01, on a card after he asked why the iPhone app had not moved to Exact and AppDrop): the
Exact app keeps the four tabs of the Swift app, Grow, Support, Ship and Chat, in that order (`HomeTab`), and it replaces
the Swift app only once it has them, ported from the Swift app. The card named the tabs Finance, Support, Product and Chats; the same morning Sahil renamed Finance Grow ("Turn Finance
into Grow"), Product Ship ("Rename Product to Ship and make a rocket") and Chats Chat ("And chats to Chat"), and the
labels and code names stay `finance`, `product` and `chats`. Ship's rocket is not an SF Symbol and the Exact SDK shows
none, so the tab keeps the hammer here until a drawing of it can ship as a picture. So the cards that wait show on Ship,
the search sits under the title of Chat, and
the pages of the Library open from an agent's page and from You, as in the Swift app. Gianfranco has the decision in
issue #628. The same day 91c93c20 took the port below out of `exact/` again at Gianfranco's request, until he and Sahil
decide, so it was not on main; #634, #636 and #637 held it. On 2026-12-02 Sahil first chose to leave it out until he
talked with Gianfranco ("It’s a choice. I want that set of tabs as a manager, he may want his set as a maker."), then
settled it the same day: the app keeps both, as the starting arrangements Manager and Maker (the tab bar, above). The
port below is back as the kinds of the Manager preset, on top of the later work of `exact/`.

Done in the port of the four tabs (issue #628, part of it; #634, #636 and #637, then the presets):

- Grow, Support and Ship are pages of `exact/app.contract`, each with a small title in the bar (#625), the Settings
  button, and one inner scroll for the to-dos (the page itself does not scroll). The data comes from the same routes of
  the Mac as the Swift app: `/v1/todos`, `/v1/business/reports/overview`, `/support` and `/v1/support/csat`, read
  by the source `loadBusiness` in `app.ts`. The demo answers with synthetic figures.
- Grow: GMV 30 days, revenue, EBITDA and net income LTM, the risk reviews past SLA, and the to-dos of the list.
  Support: volume, open, unassigned, closed in 24 hours (with the closer of most), the median resolution time (with its
  90th percentile, from the conversations closed in 24 hours, as `SupportResolution`) and CSAT, the open conversations (longest wait first, red past 8 hours), and
  the to-dos. Ship: the cards that wait as rows, then the to-dos, and no pull requests (Sahil, 2026-12-02: "For ship
  it's really a to do list, so remove all references to GitHub in the UI"). A to-do's row is its title over who has it
  and the day it came (`todoOf`, as `TodoIssue.detail`), with no number, label or login: an assignee shows by the name
  of their GitHub profile from `people` of `/v1/todos`, else by the login with a capital, and the person as You. A
  blocker file of an agent without an issue shows the person of its line `For:` (docs/blockers.md).
- A hold on a to-do of Grow, Support or Ship opens Mark as done and Won't do (the person, 2026-12-02: "Should be able
  to mark as done by tap hold straight from ship"), the two closes of the menu of the page of a to-do in the Swift app
  (`GitHubItemView.menu`). The source `closeTodo` asks the Mac to close the issue as completed or as not planned
  (`PATCH /v1/github/item`, which forgets the Mac's list of the to-dos). A to-do that is a blocker file of an agent
  (`file` and `sha` of `/v1/todos`) gets the answer at the end of the file instead (`PATCH /v1/todos {file, sha,
  reason}`, docs/blockers.md). The row and the count of the badge go at once, and a refusal brings the row back, with
  a line over the list for 6 seconds that names the to-do and gives the Mac's reason. Gumclaw's read-only copy of the
  list (`source: gumclaw` of `/v1/todos`) opens no menu. Won't do's `slash.circle` is the icon token
  `icon.slash-circle` (app.forma), so the web draws it too (`assets/icons/slash-circle.svg`). Move to each other list,
  the hold menu of a row in the Swift app (`TodoLists.swift`), is not ported.
- The badges: the to-dos of the list plus the items past SLA on the first three tabs, and the chats with unread
  messages on Chat. A to-do is an issue of antiwork/gumroad-private; its label (`finance`, `support`, `product`)
  decides the page, and an issue with none is Ship.
- The composer opens with Gumclaw on the first three tabs (#627) and with the agent of the chat elsewhere. The demo
  has no Gumclaw among its people, so it shows "Ask Coconut".
- Manager's Chat has the search field under its title (`search: chats`); its results replace the list, and its list
  has one level of sections (`sections: true`): Working, Pinned, Unread and Chats (no section for each project yet).
  Without a Pages tab the Library opens on the stack (`library`) from a "Library" row of Settings and from the menu of an
  agent's chat. Grow, Support and Ship read the Mac only in an arrangement that has one of them, again when an update
  says the business changed (`business_changed`), after a new pairing, and every ten minutes. There
  is no Brainstorm (#626).

- The tiles of Support open the detail pages of the Swift `SupportDetailView`: Volume, Open and Unassigned open the
  conversations (the volume of each of the last 7 days, the open and unassigned counts, and the open conversations with
  a search field), and Closed and Median resolution open the times to resolution (the median, the 90th percentile, the
  conversations closed in 24 hours, the buckets from under 15 minutes to over 24 hours, and who closed them). The bars
  are rows with a bar under each (a column chart does not fit at the largest text size). The tiles of Grow and Ship, and
  the CSAT tile, open nothing yet.

Not ported yet (so #628 stays open): a section for each project in Chat, the detail pages of the tiles of Grow (reports,
accounting, risk, ledger) and the CSAT page of Support, the support deck (the open conversations show their queue and date),
the decisions of risk reviews, the page of a to-do (`GitHubItemView` as a to-do: its title, assignee, text and comments,
with Mark as done, Won't do and a box that comments; a tap on a row of a list opens nothing here, and its hold has the
two closes only), and the stack of cards on Ship
(the rows open the card; the stack stays in the optional
Inbox tab). The Search tab has no tiles before the letters: the Swift Chats search (`ChatSearchField`, `OmniSearch`) shows
none either.

From December 14 a new feature of either app is built in `exact/` first, and in Swift only when a release before the
switch needs it. The Exact Build sign-in of the shared Mac expires on December 17: renew it the week before.

| Phase | Swift to port | Exact |
|---|---|---|
| 1 Live data | `APIClient`, `AppStore` (4,102), `Models`, `TunnelConnection`, `Onboarding`, pairing | Done: the pairing, the tunnel, the state and its updates, the model and effort (Model and Effort of the + menu), attachments and the SQLite cache for a launch without the Mac are in `app.ts`, `tunnel.ts` and `crypto.ts` (see Live data). Attachments and the cache need the binary of their grants |
| 2 Conversation | `ConversationView` (1,642), `Cards`, `MessagePhotos`, `MessageQueue`, `BotMentions`, `ModelSettingsView`, `LiveView`, `OmniSearch`, previews | Rows and cards done: days, the New line, senders and quotes, photos with their viewer, cards with sources, risk, previews, drafts, Undo and receipts, background processes and Library pages (see Photos and cards), the coconut that waits in photos and the working line, the editor of a draft card, the search of chats, cards and messages (see Search), and the queue (see Queue). Left: the editing, the holding and the rest of the search and the queue in Not ported, `BotMentions`, `LiveView` |
| 3 Team | `TeamChat` (2,093), `TeamChatView` (1,710), `TeamViews`, `Team`, `PeopleView` | A second family of chats and a notice board, over the same list |
| 4 Business and library | The tabs Grow, Support and Ship (`BusinessHomeView`, `BusinessWorkspaceView`, `HomeLaunchView(part: .product)`), `BusinessDashboard` and the other Business files, `Library`, `DocumentPage`, `UsageViews`, `DecisionInboxView`, `AgentProject`, `Bento`, `ChatDeckView`, `SupportDeck` (the rows of Support's open conversations and their deck) | Routes and tabs (`select(nav, name)`); Markdown for documents; charts as `svg`. Since 2026-11-30 a page of the Library already renders through the page kit in a web view (see Pages), so Markdown for documents may not be needed |
| 5 Mac | `CoconutMac` (1,599: the window, the sidebar, ⌘K, the inbox), `CoconutApp` (992: the menu bar, Sparkle), `CoconutKit` (2,166: login items, the install, pairing, the service), `CoconutTool` (428), and `ios/Coconut` as the Mac compiles it | `host.macos` in `app.json`; a layout for a wide window with the sidebar of the Swift app; the native parts below. Exact Build builds iOS only, so the Mac app builds on CI |
| 6 Release | Bundle ids, signing, TestFlight, Sparkle | Name the app `com.gumroad.coconut` so it replaces the Swift app; sign the IPA on CI as `testflight.yml` does (Exact has an EAS and a CI recipe); keys and a channel for updates. The Mac app keeps `com.gumroad.coconut.mac` and ships as `mac-release.yml` ships the Swift one |

Native parts:

| Part | Swift today | On Exact |
|---|---|---|
| Noise tunnel | `ios/Tunnel` (Noise IK and IKpsk2, 25519, ChaChaPoly, SHA-256; frames of `TunnelFrames`), `URLSessionWebSocketTask` to the relay | TypeScript in the data module (`tunnel.ts`, `crypto.ts`): a stream resource for the socket under `net.websocket`, the same frames. If a phone finds it too slow, a Swift `ExactModule` in `modules/apple/` with the same CryptoKit code. The Mac sidecar keeps `Noise.swift` unchanged |
| Push | `PushNotifications.swift`, APNs from the service | `@exact/push`: `subscribePush()` and `pushSubscription()` give `{apple: {deviceToken}}`; the app sends it to the service, which sends APNs with `apns-topic` `com.gumroad.coconut.exact` (then the final id) and a top-level `navigate`. Grants `device.notifications purpose.notifications` and `device.push`. Needs the App ID with Push and a key valid for the topic |
| Notification service | `CoconutNotificationService`, `PushShared` (207) | Swift in `exact/notification-service/` (copied for iOS builds to `modules/apple/notification-service`), with the `PushShared` files copied there (links are refused). It runs no Contract or TypeScript. It gets the app's application identifier as its Keychain group from the patch `notification-service-keychain-group.patch`, so it can read the key the app keeps. It gets no App Group |
| Share extensions | `CoconutShare`, `ShareShared`, `CoconutMacShare` | `share_target` in `app.json` derives an Apple share extension (presentation `compose` or `confirmation`); a route such as `/share` reads `searchParam(entry, "text")` and `sharedFiles(entry, "files")`, and the app asks for the project. `apps/fieldnotes` does it. The extension of the Mac is not checked |
| Mac menu bar | The status item of `mac/Sources` | A `button` with `-exact-menu="status"` is the status item; its `popovertarget` menu is the menu |
| Sparkle | `mac/Sources/CoconutApp/Updater.swift`, the feed in `updates/` | Exact updates the Contract, assets and `app.ts` of an installed Mac app with signed updates (`deploy.store.macos`). A new grant or native code still needs a new binary, so Sparkle or a notarized download stays for those. Exact's recipe `docs/recipes/mac-binary-updates.md` (new at the pin of Nov 25) links Sparkle 2.10.1 through `host.macos.swiftPackages`, with an `Updates` module in `macos/modules/` |
| Login items and the service | `CoconutKit` (`LoginItems`, `Install`, `PythonLocator`, `Launch`), `CoconutTool` (`coconut service`, `coconut sidecar`, `coconut install-source`), the two plists of `mac/LaunchAgents` and the bundled source | Not checked. The `coconut` tool can stay Swift, built apart and placed with the plists and the source by `host.macos.resources`; `SMAppService` and the menu of the login items need a Swift module in `macos/modules/` |
| Widgets and the Live Activity | `CoconutWidgets` (the widgets, the New agent control and the one Live Activity of the working agents), fed by the glance that `HomeScreenPublisher.swift` writes (`HomeScreen`) and, after the person leaves the app, by the glance that the Mac sends through the relay (`home_screen.py`) | The `activities` extension of Exact Build for the Live Activity (not tried). The component of the widget Needs you (the count of the cards that wait) stays, but `app.json` lists no widget, because its App Group made iOS end the app at each suspension (`0xdead10cc`) |

Decisions the first builds should settle: whether Exact Build takes `deploy.store.ios: "A"`, whether it includes the
notification service and the share extension, and what a build of this app costs in worker time.

Decisions the Mac phase should settle: `app.id` names the Apple bundle on both hosts, while the Mac's defaults, Keychain
items and login items are under `com.gumroad.coconut.mac`, so the Mac build needs a variant with `idSuffix` `.mac` or
its own manifest; whether `host.macos.resources` can place the plists where `SMAppService` reads them
(`Contents/Library/LaunchAgents`); and how the Exact Mac app is signed and notarized for Sparkle.
