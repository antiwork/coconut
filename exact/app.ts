// The data module of Coconut on Exact. Paired with a Mac, it answers the screens from the state of the Mac's Coconut,
// read through the relay with the tunnel of the Mac (tunnel.ts, tunnel/, docs/relay-transport.md), and sends messages
// with their files, answers, stops and reads back to it. Before a pairing it shows a pairing code; "Look around with
// demo data" answers from preview.json, a copy of a preview fixture, and the Gumroad space of
// its space preview (team-preview.json), in memory until the app launches again.
//
// The connection. The relay takes a socket without headers only with a socket ticket (`prepare` asks for it over
// HTTPS), so `socket` opens a stream resource with `?ticket=`. Its mapper only queues the bytes that come and wakes the
// answer that waits for them: the Noise handshake and the frames run in answers (`sync`, the writes), which pause
// between steps so each turn stays inside its time budget. A waiting answer goes on when another answer is asked, so
// `deliver` is asked for each event of the socket. Each connection is one round: a closed socket or an error starts the
// next round with a new ticket and a new handshake. The first read takes the Mac's whole state; each read after it
// waits on the Mac for the next change (`updates?wait=20`) and merges it, while writes go beside it on the same socket.
//
// Time. A data module reads no clock. A time of the fixture is in milliseconds from the launch (its history is
// negative: the fixture moves its server_time to the launch, as PreviewStateFixture.decode does), and a source adds the
// launch (`zero`, the contract's `time.epochAtZero`). A state of the Mac is in milliseconds from its server_time, which
// is its `zero`. So the screens hold times since 1970.
import type { Answer, Database, NativeModule, Result, Sources, Storage, StreamEvent, StreamSocket, Store } from './app.contract.d.ts';
import { attest, resetAttestation } from '@exact/attestation';
import { noPause, random, type Pause } from './crypto.ts';
import { elementOf, matchLocally } from './layout-map.ts';
import { pushFault, registerPush, relayOrDirect, unregisterPush, type PushConfig, type PushSubscription, type RelayRoute } from './push.ts';
import {
  MAX_PAYLOAD, PATIENCE, clientToken, connect, fromBase64Url, newBox, newKeys, openBox, pairingPsk, parseSetup, relayTicket, text, toBase64Url, utf8,
  type Box, type Keys, type Link, type Reply, type Setup, type Tunnel,
} from './tunnel.ts';
import preview from './preview.json';
import demoSpace from './team-preview.json';

// The relay of Coconut. A pairing setup that names another relay is refused, because the grants name this one.
const RELAY = 'https://coconut-push.gumroad.workers.dev';
const SAVED = 'coconut-pairing';
// The phone's routing key and X25519 key for notifications through the relay, and its last route (push.ts).
const PUSH = 'coconut-push';
// The picked files of a message (app:/tmp/picked), the smaller copies of photos that go to the Mac (UPLOADS), and the
// last state of the Mac (CACHE).
const UPLOADS = 'app:/tmp/upload';
// The copies of pasted pictures (pastePhotos). The first paste of a launch removes the copies of earlier launches.
const PASTED = `${UPLOADS}/pasted`;
let pasteSwept = false;
const CACHE = 'app:/data/coconut.db';
// The count of Needs you for the widget (shareNeedsYou). A kept value, because only a write of one reloads the widget.
const NEEDS_YOU = 'coconut-needs-you';
export const grants = [
  `net.fetch ${RELAY}`, 'net.websocket wss://coconut-push.gumroad.workers.dev', `secret.keep ${SAVED}`, `secret.keep ${PUSH}`,
  `secret.keep ${NEEDS_YOU}`, 'fs.read app:/tmp/picked', `fs.read ${UPLOADS}`, `fs.write ${UPLOADS}`, `sqlite.open ${CACHE}`,
  // A pasted picture is a `doc:` file of this launch (pastePhotos). A binary built before this grant cannot take an update that has it.
  'fs.read doc:/',
  // Notifications through the relay (push.ts): the system prompt, the APNs token and App Attest. A binary built
  // before these grants cannot take an update that has them.
  'device.notifications purpose.notifications', 'device.push', 'device.attestation',
].join('\n');
// How long a read of updates waits for each frame of its answer: the Mac holds it up to 25 seconds.
const LONG_POLL = 45000;

type Home = Result<'loadHome'>;
type Chat = Result<'loadChat'>;
type Agent = Home['agents'][number];
type Row = Home['chats'][number];
type Message = Chat['messages'][number];
type Blocker = Message['blocker'][number];
type Photo = Message['photos'][number];
type Draft = Blocker['drafts'][number];
type Turn = Chat['turn'];
type Live = Result<'sync'>;
type Sock = Result<'socket'>;
type PageList = Result<'loadPages'>;
type FoundPage = PageList['pages'][number];
type Notify = Result<'loadNotify'>;
type PageFile = Result<'openPage'>;
type PageAsk = Result<'readPageAsk'>;
type Inbox = Result<'loadInbox'>;
type Layout = Result<'loadArrangement'>;
type InboxItem = Inbox['items'][number];
type Found = Result<'findMessages'>;
type Snippet = Found['messages'][number]['runs'];

// The parts of the fixture that are read here.
// `task`: the task that a tap of the option gives the person's own agent, and `task_hash` its hash (a space blocker, team_asks.py).
interface FxOption { id: string; label: string; explanation: string; answer?: string; risk?: string | null; risk_level?: string | null; task?: string | null; task_hash?: string | null }
interface FxDecision {
  id: string; bot_id: string; task_id: string; title: string; explanation: string; consequences: string; proposal_preview: string;
  status: string; created_at: string; options: FxOption[]; action_type?: string; resource?: string; context?: string; risk?: string;
  risk_level?: string; uncertainty?: string; recommended_option_id?: string; sources?: Source[]; draft?: RawDraft; previews?: RawPreview[];
}
interface FxArtifact { id: string; task_id: string; title: string; preview: string }
interface FxMessage { id: string; bot_id: string; task_id: string | null; kind: string; role: string; text: string; created_at: string }
interface FxTask { id: string; bot_id: string; status: string; updated_at: string; phase?: string; phase_detail?: string; phase_started_at?: string; turn_started_at?: string }
interface FxBot { id: string; name: string; archived: boolean; unread_count: number; chat_of: string | null; chat_title: string | null }
// What a chat runs with: a model of a provider and its reasoning effort (null: the model's own default).
interface Selection { model: string; provider: string; reasoning_effort: string | null }
// A model of a catalog (`model_catalog` of GET /v1/state/settings, and of the fixture), with the efforts it takes.
interface CatalogModel { id: string; name: string; provider: string; reasoning_efforts: string[]; default_reasoning_effort: string | null }
// The models and the default of every chat: one agent folder runs the chats of an agent, so `/model` and `/effort`
// change the default.
interface Catalog { default: Selection; models: CatalogModel[] }
interface Fixture {
  server_time: string;
  bots: FxBot[];
  messages: FxMessage[];
  tasks: FxTask[];
  decisions: FxDecision[];
  artifacts: FxArtifact[];
  model_catalog: Catalog;
}
const fx = preview as unknown as Fixture;

const SECOND = 1000, MINUTE = 60000, HOUR = 3600000, DAY = 86400000;

// An ISO 8601 time in milliseconds since 1970, by the days of the civil calendar: no Date, which a data module may not
// read for the time.
const daysFromCivil = (year: number, month: number, day: number): number => {
  const y = month <= 2 ? year - 1 : year;
  const era = Math.floor(y / 400);
  const yoe = y - era * 400;
  const doy = Math.floor((153 * (month + (month > 2 ? -3 : 9)) + 2) / 5) + day - 1;
  return era * 146097 + yoe * 365 + Math.floor(yoe / 4) - Math.floor(yoe / 100) + doy - 719468;
};
const parse = (iso: string): number => {
  const m = /^(\d+)-(\d+)-(\d+)T(\d+):(\d+):(\d+)/.exec(iso);
  return m ? daysFromCivil(Number(m[1]), Number(m[2]), Number(m[3])) * DAY + Number(m[4]) * HOUR + Number(m[5]) * MINUTE + Number(m[6]) * SECOND : 0;
};

const LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';
// AgentChats.untitled: a further chat of an agent that has no title yet.
const UNTITLED = 'New agent';

// BotPhase.label, in plain words: a tool step of any kind is Working (the owner, 2026-11-30: "get rid of this jargon").
// Only thinking before the first step and writing the answer have words of their own.
const PHASES: Record<string, string> = {
  thinking: 'Thinking', working: 'Working', reading: 'Working', editing: 'Working', command: 'Working', testing: 'Working',
  searching: 'Working', browsing: 'Working', memory: 'Working', github: 'Working', helpers: 'Working', writing: 'Writing',
};

// A photo as the data module keeps it: a file of the Mac by its artifact id (`file`), or an address that the view loads
// itself (`url`: a web address, or a picture of the app's assets in the demo).
interface PhotoRef { key: string; file: string; url: string; caption: string; width: number; height: number }
// The parts of a blocker that the Mac's state and the fixture both give.
interface Source { kind: string; title: string; url?: string | null }
interface RawDraft { channel: string; recipient: string; body: string; sender?: string | null; subject?: string | null; reply_to?: string | null }
interface RawPreview { artifact_id: string; caption: string; width: number; height: number }
interface Opt { id: string; label: string; explanation: string; recommended: boolean; risk: string; reason: string; answer: string; task?: string; taskHash?: string }
// A blocker as a chat shows it, before the answer that the phone holds for it (`answers`).
interface BlockerData {
  ref: string; title: string; sources: string[]; diff: string; context: string[]; risk: string; reason: string; stale: boolean;
  previews: PhotoRef[]; draft: Draft | null; options: Opt[]; status: string; refreshing: boolean; decidedBy: string; selected: string;
  outcome: string; earlier: string; revised: boolean; revision: number; draftHash: string; previewsHash: string; agentTask?: string;
  // The kind of the decision (`action_type`): a native approval needs a tap for any choice but no.
  kind?: string;
  // The list of the blocker (`RawDecision.kind`): finance, support or product.
  list?: string;
  // True for a blocker of priority high or urgent (team_asks.URGENT): its label line starts with "Urgent".
  urgent?: boolean;
}
// A row of a chat. `from` joins the photos that one agent sent one after another into one row (Message.photoSender).
// `reads` marks words that the person wrote in the chat, which read it (`unread.mark_read`): not a file, a photo or the
// answer to a blocker.
interface Msg {
  id: string; kind: string; mine: boolean; author: string; at: number; title: string; body: string; detail: string; failed: boolean;
  sender: string; quote: string; quoteAuthor: string; photos: PhotoRef[]; blocker: BlockerData | null; from: string; reads: boolean;
  reactions: string[];
  // The person's own reactions among `reactions`, in a chat with a space agent (absent: all of them).
  chosen?: string[];
  // A blocker of a blocker or the tap answer of one (`quiet`): it counts only in Inbox, never in the row of its chat.
  // `entry` is the ID of a message of a chat with a space agent.
  quiet?: boolean;
  // Words of an agent that still come: no reply goes to them yet, and they make no haptic until they end.
  // A row that the service takes no reply or reaction to: a Stop's note of the system shows as words.
  fixed?: boolean;
  streaming?: boolean;
  entry?: string;
}
// The newest message that came from another side and is whole (`heard` of a chat).
const heardOf = (messages: Msg[]): Msg | undefined => [...messages].reverse().find((m) => !m.mine && !m.streaming && m.kind !== 'activity');
// The read position (`first`) of the newest whole reply of the other side in a chat with a space agent: never a question
// or a blocker row, so an automatic read stops before them (`readTo` of a chat).
const replyRead = (chat: ChatState): number => {
  const replies = new Set(chat.messages.filter((m) => !m.mine && !m.streaming && m.kind !== 'asked' && m.kind !== 'blocker').map((m) => m.entry));
  return (directOf(chat.id)?.messages ?? []).reduce((most, m) => (replies.has(m.id) ? Math.max(most, m.first) : most), 0);
};
// A turn that runs: `startedAt` is the start of its newest step (the Mac's `phase_started_at`). `turnAt` is the start of
// the turn (the Mac's `turn_started_at`), which the working line and the row of the chat time; absent, the turn started
// with its step.
interface Run { startedAt: number; turnAt?: number; phase: string; detail: string }
// A message that waits for the next turn of a chat: the task that holds it, its words as the Mac keeps them
// (ATTACHMENT_ONLY for files alone), the ids of its files on the Mac, and whether it went to the running turn already
// (`steering`), after which it no longer changes.
interface Held { id: string; task: string; text: string; files: string[]; state: 'queued' | 'steering' }
interface ChatState {
  id: string;
  kind: 'agent' | 'direct';
  agentId: string;
  agentName: string;
  title: string;
  // The title of the chat itself (Bot.chatLabel), which its header shows; the list names the agent before it.
  label: string;
  messages: Msg[];
  run: Run | null;
  unread: number;
  // The newest message that the person read (`last_read_message_id`): the New line goes under it.
  readMark: string;
  // The person can rename it: an agent of this Mac or a further chat of one, not Coconut and not Personal.
  renamable?: boolean;
  // An archived chat of the Mac. It shows in Idle with the others, but gives its agent no place in the picker.
  archived?: boolean;
  muted?: boolean;
  // The messages that a task of the chat holds for its next turn, oldest first: each shows as a bubble of the person
  // with Delivered under it. `coconut` is the Coconut chat.
  queue: Held[];
  coconut: boolean;
  // A chat with a space agent: the space bot ID of the agent, and the chat (docs/team-log.md,
  // "Conversations with an agent"): `main`, the ID of one that the person started, or '' on a Mac without them.
  directAgent?: string;
  thread?: string;
  // The Mac's mark of a blocker chat: true for one, false for a chat about a page, absent from an older
  // Mac (blockerTitleOf then reads the old rule).
  blockerChat?: boolean;
  // The blockers that messages of the person in this chat answer (`reply_to` of a chat with a space agent): the chat
  // started from each of them (chatsOf).
  answers?: string[];
}
// A blocker that waits for the person, with the chat that holds it, the time it was made, and when the person kept it for
// later (`inbox_deferred_at`, 0 for never): Inbox shows those last.
interface Wait { ref: string; chat: string; at: number; later: number }
interface State {
  // The epoch of time 0: null for the fixture, whose 0 is the launch; the server_time of a state of the Mac.
  zero: number | null;
  chats: Map<string, ChatState>;
  agents: Agent[];
  waits: Wait[];
  // The name of the first space of the Mac, or empty: the title of the people in the list of agents.
  spaceName: string;
  counter: number;
  // The main agent: the bot that the Mac marks `coconut` (coconut_chat.py), or the demo's Coconut.
  mainId: string;
}

const message = (id: string, kind: string, mine: boolean, at: number, body: string, extra: Partial<Msg> = {}): Msg => {
  // Words of Ask Coconut carry one line for the agent that names what the person was looking at (`aboutLine`); the
  // person's bubble shows their words and the thing as a small "About" line under them.
  const about = kind === 'text' && mine ? aboutOf(body) : null;
  return {
    id, kind, mine, author: '', at, title: '', body: about ? about.words : body, detail: about ? `About: ${about.title}` : '', failed: false,
    sender: '', quote: '', quoteAuthor: '', photos: [], blocker: null, from: '', reads: false, reactions: [], ...extra,
  };
};

// What the person was looking at when they used Ask Coconut, as one plain line that the agent reads after the words.
// It names a page by its title, key and agent, or a blocker by its blocker and agent.
const ABOUT = '(The person was looking at ';
const aboutLine = (kind: string, title: string, key: string, agent: string): string => (kind === 'page'
  ? `${ABOUT}the page "${title}", key ${key}${agent === '' ? '' : `, written by ${agent}`}.)`
  : `${ABOUT}the to-do "${title}" of ${agent}.)`);
const aboutOf = (text: string): { words: string; title: string } | null => {
  const at = text.lastIndexOf(`\n\n${ABOUT}`);
  if (at < 0 || !text.trimEnd().endsWith('.)')) return null;
  const line = text.slice(at + 2);
  const title = /"([^"]*)"/.exec(line)?.[1] ?? '';
  return title === '' ? null : { words: text.slice(0, at), title };
};

// MARK: Blockers

// A decision of the Mac's state or of the fixture, as far as a blocker reads it.
interface RawDecision {
  id: string; title: string; status: string; options: FxOption[]; revision?: number; explanation?: string | null;
  context?: string | null; uncertainty?: string | null; risk?: string | null; risk_level?: string | null; assessment_stale?: boolean | null;
  action_type?: string; resource?: string | null; recommended_option_id?: string | null; sources?: Source[] | null;
  merge_pr_url?: string | null; merge_pr_diff?: { additions: number; deletions: number; changed_files: number } | null;
  draft?: RawDraft | null; draft_hash?: string | null; previews?: RawPreview[] | null; previews_hash?: string | null;
  agent_task_id?: string | null; selected_option_id?: string | null; selected_option_label?: string | null; outcome?: string | null; decided_by?: string | null;
  previous_decision_id?: string | null; replaced_by_decision_id?: string | null; source_refreshing?: boolean | null;
  // The list of the blocker that its blocker file names (`Kind: finance|support|product`).
  kind?: string | null;
  // The priority of the blocker (low, medium, high or urgent). An older service sends none, and the blocker shows no mark.
  priority?: string | null;
}

// DecisionRisk.label.
const riskLabel = (level: string | null | undefined): string => (level === 'low' ? 'Low risk' : level === 'medium' ? 'Medium risk'
  : level === 'high' ? 'High risk' : level === 'not_assessed' ? 'Risk not assessed' : 'Risk');
const SOURCE_LABELS: Record<string, string> = { email: 'Email', issue: 'Issue', pull_request: 'PR' };
const thousands = (n: number): string => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
const said = (text: string | null | undefined): string => (text ?? '').trim();

// Decision.cardSources: each source once, with a title, and the pull request of a merge blocker when no source names it.
// A line names its kind and title (DecisionSources); the app opens no link yet.
const sourceLines = (d: RawDecision): string[] => {
  const sources = [...(d.sources ?? [])];
  const pr = /^https:\/\/github\.com\/[^/]+\/([^/]+)\/pull\/(\d+)$/.exec(d.merge_pr_url ?? '');
  if (pr && !sources.some((s) => s.url === d.merge_pr_url)) sources.push({ kind: 'pull_request', title: `${pr[1]} #${pr[2]}`, url: d.merge_pr_url });
  const lines: string[] = [];
  for (const s of sources) {
    const line = `${SOURCE_LABELS[s.kind] ?? 'Source'} · ${s.title.trim()}`;
    if (s.title.trim() !== '' && !lines.includes(line)) lines.push(line);
  }
  return lines;
};

// Decision.cardContext in paragraphs: the context, else the explanation unless it repeats the title, then an unknown
// that the context does not name, and the resource of a native approval.
const contextOf = (d: RawDecision): string[] => {
  const recap = said(d.context);
  const text = recap === '' ? said(d.explanation) : recap;
  let summary = text === d.title ? '' : text;
  const unknown = said(d.uncertainty);
  if (d.assessment_stale !== true && unknown !== '' && !summary.toLowerCase().includes(unknown.toLowerCase())) {
    summary = [summary, unknown].filter((part) => part !== '').join('\n\n');
  }
  const resource = said(d.resource);
  if (d.action_type === 'native_approval' && resource !== '' && !summary.includes(resource)) {
    summary = [summary, resource].filter((part) => part !== '').join('\n');
  }
  return summary === '' ? [] : summary.split('\n\n').map((part) => part.trim()).filter((part) => part !== '');
};

// Decision.cardOptions: the recommended option first. A file blocker without options takes Save file and Do not save, and
// a draft blocker takes Send and Discard (MessageDraftActions), whatever options it names.
const optionsOf = (d: RawDecision): Opt[] => {
  const stale = d.assessment_stale === true;
  if (d.draft) {
    return [
      { id: 'send', label: 'Send', explanation: '', recommended: false, risk: '', reason: '', answer: 'approve' },
      { id: 'discard', label: 'Discard', explanation: '', recommended: false, risk: '', reason: '', answer: 'reject' },
    ];
  }
  const raw: FxOption[] = d.options.length === 0 && d.action_type === 'create_file'
    ? [{ id: 'save-file', label: 'Save file', explanation: `Create ${said(d.resource)} on the Mac.`, answer: 'approve' },
      { id: 'do-not-save', label: 'Do not save', explanation: 'Create no file.', answer: 'reject' }]
    : d.options;
  const options = raw.map((o): Opt => ({
    id: o.id, label: o.label, explanation: o.explanation ?? '', recommended: o.id === d.recommended_option_id,
    risk: !stale && said(o.risk) !== '' ? riskLabel(o.risk_level) : '', reason: stale ? '' : said(o.risk), answer: o.answer ?? 'approve',
    task: o.task ?? '', taskHash: o.task_hash ?? '',
  }));
  const first = options.findIndex((o) => o.recommended);
  return first > 0 ? [options[first], ...options.slice(0, first), ...options.slice(first + 1)] : options;
};

// A blocker from a decision. `all` names the blockers of the state, for the earlier choice of a follow-up.
const blockerOf = (d: RawDecision, all: Map<string, RawDecision>): BlockerData => {
  const stale = d.assessment_stale === true;
  const diff = d.merge_pr_url && d.merge_pr_diff
    ? `+${thousands(d.merge_pr_diff.additions)} −${thousands(d.merge_pr_diff.deletions)} · ${thousands(d.merge_pr_diff.changed_files)} ${d.merge_pr_diff.changed_files === 1 ? 'file' : 'files'}`
    : '';
  const previous = d.previous_decision_id ? all.get(d.previous_decision_id) : undefined;
  const draft = d.draft ? {
    via: d.draft.channel ?? '', from: said(d.draft.sender), to: d.draft.recipient ?? '', replyTo: said(d.draft.reply_to),
    subject: said(d.draft.subject), body: d.draft.body ?? '',
  } : null;
  return {
    ref: d.id, title: d.title, sources: sourceLines(d), diff, context: contextOf(d), stale,
    risk: !stale && said(d.risk) !== '' ? riskLabel(d.risk_level) : '', reason: stale ? '' : said(d.risk),
    previews: (d.previews ?? []).map((p) => ({ key: `file:${p.artifact_id}`, file: p.artifact_id, url: '', caption: p.caption ?? '', width: p.width ?? 0, height: p.height ?? 0 })),
    draft, options: optionsOf(d), status: d.status, refreshing: d.status === 'refreshing' || (d.status === 'pending' && d.source_refreshing === true),
    decidedBy: d.decided_by ?? '', selected: d.selected_option_label ?? '', outcome: said(d.outcome),
    earlier: previous && previous.status !== 'replied' && previous.selected_option_label ? `Earlier choice: ${previous.selected_option_label}` : '',
    revised: !!d.replaced_by_decision_id, revision: d.revision ?? 0, draftHash: d.draft_hash ?? '', previewsHash: d.previews_hash ?? '', agentTask: d.agent_task_id ?? '', kind: d.action_type ?? '', list: said(d.kind),
    urgent: ['high', 'urgent'].includes(said(d.priority).toLowerCase()),
  };
};

// The answers that the phone holds for blockers, by blocker (OutgoingAnswer): the option, its label, the request as the
// person made it at the tap (AnswerRequest: the answer, the option that it names, the revision and the hashes of the
// blocker that showed), and whether it still waits for its Undo or goes to the Mac. `failures` say why the last answer to a blocker did not go.
interface Answering {
  id: string; option: string; label: string; answer: string; optionId: string | null; revision: number; draftHash: string; previewsHash: string;
  taskHash: string; sending: boolean; undone: boolean;
}
const answers = new Map<string, Answering>();
let choices = 0;
// The answers that go without the rest of their wait, because the app left the screen.
const hurried = new Set<string>();
const failures = new Map<string, string>();
// The Idempotency-Key of a reply in words to a blocker, by blocker and words, until the Mac answers it (replyBlocker).
const replyKeys = new Map<string, string>();
// How long an answer waits for its Undo before it goes (AppStore.answerUndoSeconds).
const UNDO_WAIT = 10000;

// DecisionSelection: the receipt of a blocker that is not pending, its mark, and whether it is dimmed.
const SERVICE_DECIDERS = new Set(['cancellation', 'archive', 'workflow_permission']);
const CHOICES = new Set(['approved', 'executed', 'rejected', 'modified', 'replied']);
// The status of the turn of an option's task, as the receipt names it.
const AGENT_TASK: Record<string, string> = { completed: 'done', failed: 'failed', cancelled: 'stopped', needs_you: 'asks you' };
const receiptOf = (c: BlockerData, gone: boolean, choosing: string): { label: string; mark: string; dim: boolean; note: string } => {
  const byService = SERVICE_DECIDERS.has(c.decidedBy);
  const pending = c.status === 'pending' && !c.refreshing;
  const check = CHOICES.has(c.status) && !byService;
  const told = c.outcome === '' ? '' : c.outcome.length <= 80 && !c.outcome.includes('\n') ? c.outcome : 'Closed';
  let label: string;
  if (gone) label = 'Dismissed';
  else if (byService) label = told || 'Closed';
  else if (c.draft) {
    label = ['pending', 'approved', 'executed'].includes(c.status) ? 'Approved for sending' : c.status === 'rejected' ? 'Discarded'
      : c.status === 'failed' ? 'Could not finish' : told || 'Closed';
  } else if (choosing !== '') label = choosing;
  else if (c.selected !== '') label = c.selected;
  else if (c.status === 'resolved' && told !== '') label = told;
  else label = c.status.slice(0, 1).toUpperCase() + c.status.slice(1);
  const mark = gone ? 'symbol:close' : c.status === 'failed' ? 'symbol:alert' : pending ? 'symbol:sf/arrow.up' : check ? 'symbol:checkmark' : '';
  // The tap of an option with a task started a turn of the person's own agent (team_asks.py): the line under the receipt
  // gives the status of that turn, never the agent's words.
  const turn = !c.agentTask ? undefined : latest?.tasks.find((t) => t.id === c.agentTask);
  return { label, mark, dim: !gone && c.status !== 'pending' && c.status !== 'failed' && !check,
    note: turn ? `Your agent: ${AGENT_TASK[turn.status] ?? 'working'}` : '' };
};

// MARK: Photos

// The files of photos that the phone keeps (a tile and a larger copy of each), by artifact id, and the ones that did not
// load this launch. The copies live in the scratch folder of uploads, which the grants of build 19 name.
const PHOTOS = 'app:/tmp/upload/photos';
interface KeptPhoto { tile: string; full: string }
const kept = new Map<string, KeptPhoto>();
const unloadable = new Set<string>();
// How large a tile and the viewer's copy are: a tile of 280 points on a phone of 3 pixels a point, and a photo that
// fills a screen.
const TILE_SIDE = 840;
const FULL_SIDE = 2400;

// FileRules.isImageName: the files that the chat shows as photos.
const IMAGE_NAME = /\.(png|jpe?g|gif|webp|hei[cf])$/i;
// The title of a chat that opened with files and no words: Photo for pictures, else the name of the first file.
const filesTitle = (files: Array<{ name: string; type: string }>): string =>
  files.length === 0 ? '' : files.every((f) => f.type.toLowerCase().startsWith('image/') || IMAGE_NAME.test(f.name)) ? 'Photo' : files[0].name;
// The title of each chat with a space agent that opened with files, kept once its first message was loaded (directsOf),
// and with the cache of the state (`titles`), as a later launch loads only the newest page of messages.
const openedTitle = new Map<string, string>();
// TranscriptPresentation.photo: a message that is one Markdown image line, `![caption](address)`, with a web address or
// a file of the Mac (`coconut-file://<id>`); or the older form, an image address with an optional caption line above.
const photoIn = (text: string): { address: string; caption: string } | null => {
  if (text.length > 2048) return null;
  const lines = text.split(/\r?\n/).map((line) => line.trim()).filter((line) => line !== '');
  if (lines.length === 1) {
    const m = /^!\[((?:\\.|[^\]\\])*)\]\((?:<([^<>]+)>|([^\s<>()]+))\)$/.exec(lines[0]);
    const address = m ? (m[2] ?? m[3]).replace(/ /g, '%20') : '';
    if (m && /^(https|coconut-file):\/\/[^/\s]+/i.test(address)) return { address, caption: m[1].replace(/\\(.)/g, '$1') };
  }
  if (lines.length < 1 || lines.length > 2) return null;
  const address = lines[lines.length - 1];
  if (address.includes(' ') || !/^https:\/\/[^/\s]+/i.test(address) || !IMAGE_NAME.test(address.split(/[?#]/)[0])) return null;
  return { address, caption: lines.length === 2 ? lines[0] : '' };
};
const photoRef = (address: string, caption: string): PhotoRef => {
  const file = /^coconut-file:\/\/([0-9a-f-]{36})/i.exec(address);
  return file
    ? { key: `file:${file[1].toLowerCase()}`, file: file[1].toLowerCase(), url: '', caption, width: 0, height: 0 }
    : { key: `url:${address}`, file: '', url: address, caption, width: 0, height: 0 };
};
// The photo as a tile shows it: a file of the Mac once the phone keeps it, an address at once.
const photoOf = (p: PhotoRef): Photo => {
  if (p.file === '') return { key: p.key, src: p.url, full: p.url, caption: p.caption, state: 'ready', width: p.width, height: p.height };
  const have = kept.get(p.file);
  const state = have ? 'ready' : unloadable.has(p.file) ? 'failed' : 'loading';
  return { key: p.key, src: have?.tile ?? '', full: have?.full ?? '', caption: p.caption, state, width: p.width, height: p.height };
};

// MARK: Messages

// TranscriptPresentation.visibleMessages: what a chat leaves out. A reply still streaming without words, a blocker that the
// person answered in words (the answer shows in its place), reactions, the silence marker, settings notices, a generic
// "Working" or "Done" beside a real result, empty texts, the marker of a message of files alone, and the second copy of
// an answer that older workers kept as a file.
const GENERIC_PROGRESS = new Set(['working', 'working on your request', 'preparing an answer']);
const GENERIC_DONE = new Set(['ready to review', 'done', 'complete', 'completed', 'task complete', 'task completed', 'work complete', 'work completed']);
const isLabel = (text: string, labels: Set<string>): boolean => text.length <= 40 && labels.has(text.trim().replace(/^[.!…]+|[.!…]+$/g, '').toLowerCase());
const LEGACY_SETTINGS = 'New actions use this permission mode. An action already executing may finish.';

const kindName = (kind: string): string => kind.slice(0, 1).toUpperCase() + kind.slice(1);

// The demo's main agent.
const DEMO_MAIN = 'demo-coconut';
// The chat of the fixture that works, and its running task.
const SUPPORT = '00000000-0000-4000-8000-000000000002';
const SUPPORT_TASK = '00000000-0000-4000-8000-000000000023';

const build = (): State => {
  const server = parse(fx.server_time);
  const rel = (iso: string): number => parse(iso) - server;
  const chats = new Map<string, ChatState>();
  const agents: Agent[] = [];
  const waits: Wait[] = [];
  const bySent = (a: FxMessage, b: FxMessage): number => (a.created_at < b.created_at ? -1 : a.created_at > b.created_at ? 1 : 0);
  const all = new Map<string, RawDecision>(fx.decisions.map((d) => [d.id, d]));

  for (const bot of fx.bots) {
    const messages = fx.messages.filter((m) => m.bot_id === bot.id).sort(bySent).map((m): Msg => {
      const at = rel(m.created_at);
      // A blocker and a file are messages with no words: the task they belong to names them.
      const blockerRow = m.kind === 'decision' ? fx.decisions.find((d) => d.task_id === m.task_id) : undefined;
      const artifact = m.kind === 'artifact' ? fx.artifacts.find((a) => a.task_id === m.task_id) : undefined;
      if (blockerRow) return message(m.id, 'blocker', false, at, '', { blocker: blockerOf(blockerRow, all) });
      if (artifact) return message(m.id, 'artifact', false, at, artifact.preview, { title: artifact.title });
      return message(m.id, m.kind === 'activity' ? 'activity' : 'text', m.role === 'user', at, m.text, { reads: m.role === 'user' && m.kind === 'text' });
    });
    const agent = bot.chat_of ?? bot.id;
    if (!bot.chat_of) agents.push({ id: bot.id, name: bot.name });
    const label = bot.chat_of ? said(bot.chat_title) || UNTITLED : bot.name;
    // The New line goes under the newest message that the person read: the fixture counts the unread ones.
    const read = bot.unread_count > 0 ? messages[messages.length - 1 - bot.unread_count] : undefined;
    chats.set(bot.id, {
      id: bot.id, kind: 'agent', agentId: bot.chat_of ?? bot.id, agentName: bot.name, title: bot.chat_of ? `${bot.name} · ${label}` : bot.name,
      label, messages, run: null, unread: bot.unread_count, readMark: read?.id ?? '',
      queue: [], coconut: false, renamable: true,
    });
    for (const d of fx.decisions) {
      if (d.bot_id === bot.id && d.status === 'pending') waits.push({ ref: d.id, chat: bot.id, at: rel(d.created_at), later: 0 });
    }
  }
  demoExtras(chats, rel, waits);
  // The demo's main agent, Coconut: the fixture has none.
  agents.unshift({ id: DEMO_MAIN, name: 'Coconut' });
  chats.set(DEMO_MAIN, {
    id: DEMO_MAIN, kind: 'agent', agentId: DEMO_MAIN, agentName: 'Coconut', title: 'Coconut', label: 'Coconut',
    run: null, unread: 0, readMark: '', queue: [], coconut: true,
    messages: [
      message('demo-main-1', 'text', true, -20 * HOUR, 'Water the plants tonight', { reads: true }),
      message('demo-main-2', 'text', false, -20 * HOUR + MINUTE, 'Added to your to-dos for tonight.'),
      message('demo-main-3', 'text', true, -50 * MINUTE, 'Find out which sellers the Friday refunds touched.', { reads: true }),
      message('demo-main-4', 'text', false, -49 * MINUTE, 'I am matching the refunds to their sellers now.'),
      message('demo-main-6', 'page', false, -48 * MINUTE, '', { title: 'Revenue by category', detail: 'preview-revenue' }),
      // The blocker of an ask of the space agent Gumclaw, as the Mac makes it in the Coconut chat.
      message('demo-main-7', 'blocker', false, -12 * MINUTE, '', {
        quiet: true,
        blocker: {
          ref: 'demo-team-ask', list: 'support', title: 'Refund the two orders of Studio A?', sources: [], diff: '', context: ['Gumclaw asks you in Antiwork.', 'Two refunds wait. Both are under $50.'],
          risk: '', reason: '', stale: false, previews: [], draft: null, status: 'pending', refreshing: false, decidedBy: '', selected: '', outcome: '', earlier: '',
          revised: false, revision: 1, draftHash: '', previewsHash: '',
          options: [
            { id: '0', label: 'Refund both', explanation: '', recommended: false, risk: '', reason: '', answer: 'approve' },
            { id: '1', label: 'Wait for Monday', explanation: '', recommended: false, risk: '', reason: '', answer: 'approve' },
          ],
        },
      }),
    ],
  });
  waits.push({ ref: 'demo-team-ask', chat: DEMO_MAIN, at: -12 * MINUTE, later: 0 });

  // A task that works is the running turn of its agent, with its newest step: the phase, its detail and its start, as
  // AppStore.runningPhase reads them. A task without a step yet starts at its last update and thinks.
  for (const task of fx.tasks) {
    const chat = chats.get(task.bot_id);
    if (!chat || task.status !== 'working') continue;
    chat.run = {
      startedAt: rel(task.phase_started_at ?? task.updated_at), turnAt: rel(task.turn_started_at ?? task.phase_started_at ?? task.updated_at),
      phase: (task.phase && PHASES[task.phase]) || PHASES.thinking, detail: task.phase_detail ?? '',
    };
  }
  // Support works, and two messages wait for its next turn (MessageQueue): one that the running turn can take now, and
  // one with a file, which waits for the next turn.
  const support = chats.get(SUPPORT);
  if (support?.run) {
    support.queue = [
      { id: 'demo-queued-1', task: SUPPORT_TASK, text: 'Add how much each seller was refunded.', files: [], state: 'queued' },
      { id: 'demo-queued-2', task: SUPPORT_TASK, text: 'Use this list of sellers we already contacted.', files: [], state: 'queued' },
    ];
    const last = newest(support);
    for (const [i, h] of support.queue.entries()) {
      everHeld.set(h.id, h.task);
      support.messages.push(message(h.id, 'text', true, last + (i + 1) * MINUTE, h.text, { reads: true }));
    }
  }

  // The first agent has a blocker that waits for 5 hours, and a turn before it that stopped on an error of the model's
  // service: the stop stays where it happened, and the row of the agent shows no state for it.
  const first = fx.bots.find((b) => !b.archived && !b.chat_of);
  const releases = first ? chats.get(first.id) : undefined;
  if (first && releases) {
    for (const w of waits) if (w.chat === first.id) w.at = -5 * HOUR;
    const at = (releases.messages[0]?.at ?? 0) - 10 * MINUTE;
    releases.messages.unshift(
      message('demo-stopped-1', 'text', true, at, 'Ship the retry fix.', { reads: true }),
      message('demo-stopped-2', 'activity', false, at + MINUTE, stoppedLine('The model provider returned a server error before this reply completed.')),
    );
  }

  // A space has no chat of people (people write to people in Messages): the demo has its space agent only.
  // The space agent of the demo space, in its one-to-one chat (`openDirect`).
  chats.set(DEMO_SPACE_AGENT, {
    id: DEMO_SPACE_AGENT, kind: 'direct', agentId: '', agentName: 'Gumclaw', title: 'Gumclaw', label: 'Gumclaw',
    run: null, unread: 1, readMark: '', queue: [], coconut: false, directAgent: DEMO_SPACE_AGENT.slice(3), thread: 'main',
    messages: [
      message(`${DEMO_SPACE_AGENT}-1`, 'text', true, -26 * MINUTE, 'Which sellers got the Friday refund twice?', { reads: true }),
      message(`${DEMO_SPACE_AGENT}-2`, 'text', false, -25 * MINUTE, 'Two: **Studio A** and **Studio B**. I reversed the second refund of each and wrote to both.', { author: 'Gumclaw' }),
      // Two photos that the agent sent one after another, each with its caption: one row (directRows).
      ...[['failed-payouts', 'Failed payouts by reason'], ['webhook-answers', 'Webhook answers by hour']].map(([name, caption], i) => message(`${DEMO_SPACE_AGENT}-p${i}`, 'photos', false, -24 * MINUTE + i * SECOND, '', {
        author: 'Gumclaw', from: `assistant ${DEMO_SPACE_AGENT.slice(3)}`, photos: [{ key: `url:assets/demo/${name}.png`, file: '', url: `assets/demo/${name}.png`, caption, width: 1260, height: 810 }],
      })),
      // Three tables, to test how a table sets its rows: three short columns, four columns with a long last cell, six columns.
      ...[
        '| Account | Held | Decision |\n| --- | --- | --- |\n| paulmcallister | $3.1k | Hold stands |\n| studio-a | $420 | Release |\n| norah.k | $1.2k | Hold stands |\n| bytecraft | $88 | Release |\n| lena-art | $2.7k | Review |\n| mikaoyama | $640 | Release |\n| northwind | $5.0k | Hold stands |',
        '| Account | Held | Decision | Why |\n| --- | --- | --- | --- |\n| paulmcallister | $3.1k | Hold stands | The seller changed the bank account twice this month. The second change came one day before the payout. |\n| studio-a | $420 | Release | Both refunds are under $50 and the buyers wrote to us. |',
        '| Account | Held | Decision | Country | Since | Owner |\n| --- | --- | --- | --- | --- | --- |\n| paulmcallister | $3.1k | Hold stands | Ireland | Nov 2 | Support |\n| studio-a | $420 | Release | Germany | Oct 11 | Finance |\n| norah.k | $1.2k | Hold stands | Kenya | Dec 1 | Support |',
      ].map((body, i) => message(`${DEMO_SPACE_AGENT}-t${i}`, 'text', false, -23 * MINUTE + i * SECOND, body, { author: 'Gumclaw' })),
      // An ask of a blocker, which waits in Inbox (`demo-team-ask` of the Coconut chat).
      message(`${DEMO_SPACE_AGENT}-3`, 'asked', false, -12 * MINUTE, '- Refund both\n- Wait for Monday', { title: 'Refund the two orders of Studio A?', author: 'Gumclaw', quiet: true, entry: 'demo-ask-refund' }),
    ],
  });
  // A chat that the person started with the space agent, with a blocker that the person answered by a tap.
  const offsite = `${DEMO_SPACE_AGENT}-demooffsite`;
  chats.set(offsite, {
    ...(chats.get(DEMO_SPACE_AGENT) as ChatState), id: offsite, title: 'Plan the team offsite', label: 'Plan the team offsite', unread: 0, thread: 'demooffsite',
    messages: [
      message(`${offsite}-1`, 'text', true, -3 * HOUR, 'Plan the team offsite\nTwo days in May, for 8 people.', { reads: true }),
      message(`${offsite}-2`, 'text', false, -3 * HOUR + MINUTE, 'Two hotels have rooms for 8 on 14 and 15 May. **Lakeside** is quieter, **City Center** is closer to the office.', { author: 'Gumclaw' }),
      message(`${offsite}-3`, 'asked', false, -3 * HOUR + MINUTE, '- Lakeside\n- City Center', { title: 'Which hotel?', author: 'Gumclaw', quiet: true }),
      message(`${offsite}-4`, 'chose', true, -3 * HOUR + 3 * MINUTE, 'Lakeside', { quiet: true }),
      message(`${offsite}-5`, 'text', false, -3 * HOUR + 4 * MINUTE, 'Booked **Lakeside** for 14 and 15 May. I will send the agenda tomorrow.', { author: 'Gumclaw' }),
    ],
  });
  // A blocker chat that the Mac marks (`card: true`), which waits for nothing: leaving it closes it. And a
  // chat about a page (`card: false`), which stays.
  for (const [thread, title, blocker, asked, told] of [
    ['democard', 'Pause the payout emails?', true, 'Pause them until Monday.', 'Paused until Monday at 9.'],
    ['demopage', 'Weekly summary', false, 'Add the refunds to the weekly summary.', 'Added. The page shows them under Highlights.'],
  ] as const) {
    const id = `${DEMO_SPACE_AGENT}-${thread}`;
    chats.set(id, {
      ...(chats.get(DEMO_SPACE_AGENT) as ChatState), id, title, label: title, unread: 0, thread, blockerChat: blocker,
      messages: [
        message(`${id}-1`, 'text', true, -5 * HOUR, asked, { reads: true }),
        message(`${id}-2`, 'text', false, -5 * HOUR + MINUTE, told, { author: 'Gumclaw' }),
      ],
    });
  }
  // Chats that started from a blocker (chatsOf). The Mac names the chat of a blocker by its ID and moves its ask into it;
  // a reply of the person names its blocker (`answers`). One chat for the fees blocker, one with a title of its own for the
  // summary blocker, three for the merge blocker, and a fourth of it that the person deleted, which does not show.
  for (const [thread, title, ref, at, asked, told, archived] of [
    ['demosummary', 'Who gets the summary?', 'demo-team-page-0', -2 * HOUR, 'Who gets the summary?', 'Everyone in the team channel, each Monday at 9.', false],
    ['demo-team-fees', 'Merge the one-sentence fix of the fees page?', 'demo-team-fees', -40 * MINUTE, 'Which sentence does the fix change?', 'The line under Fees: it now says 10% plus 30¢.', false],
    ['demomerge1', 'When does the Friday run end?', 'demo-team-merge', -20 * MINUTE, 'When does the Friday run end?', 'At about 15:10 UTC. The last batch is the largest.', false],
    ['demomerge2', 'Who reviewed the retry fix?', 'demo-team-merge', -3 * HOUR, 'Who reviewed the retry fix?', 'Two reviewers approved it this morning.', false],
    ['demomerge3', 'Hold the merge until Monday', 'demo-team-merge', -26 * HOUR, 'Hold the merge until Monday', 'Noted. I keep the pull request open until Monday.', false],
    ['demomerge4', 'Test the fix on a copy first', 'demo-team-merge', -50 * HOUR, 'Test the fix on a copy first', 'The copy paid each seller once.', true],
  ] as const) {
    const id = `${DEMO_SPACE_AGENT}-${thread}`;
    chats.set(id, {
      ...(chats.get(DEMO_SPACE_AGENT) as ChatState), id, title, label: title, unread: 0, thread, answers: [ref], archived,
      messages: [
        ...(thread === ref ? [message(`${id}-0`, 'asked', false, at - MINUTE, '', { title, author: 'Gumclaw', quiet: true, entry: ref })] : []),
        message(`${id}-1`, 'text', true, at, asked, { reads: true }),
        message(`${id}-2`, 'text', false, at + MINUTE, told, { author: 'Gumclaw' }),
      ],
    });
  }
  return { zero: null, chats, agents, waits, spaceName: demoSpace.name, counter: 0, mainId: DEMO_MAIN };
};

// What the demo shows besides the fixture, so its chats have the parts that the fixture lacks: a photo, a page of the
// Library, a draft blocker and two long blockers in Payouts, and a background process that finished and a blocker with a source, a risk, a recommended option and a
// preview in a chat of Releases. The pictures are in the app's assets (assets/demo), charts of the numbers that the
// fixture's messages give.
const demoExtras = (chats: Map<string, ChatState>, rel: (iso: string) => number, waits: Wait[]): void => {
  const add = (chatId: string, row: Msg): void => {
    const chat = chats.get(chatId);
    if (!chat) return;
    chat.messages = [...chat.messages, row].sort((a, b) => a.at - b.at);
    if (row.blocker?.status === 'pending') waits.push({ ref: row.blocker.ref, chat: chatId, at: row.at, later: 0 });
  };
  const blocker = (ref: string, extra: Partial<BlockerData>): BlockerData => ({
    ref, title: '', sources: [], diff: '', context: [], risk: '', reason: '', stale: false, previews: [], draft: null, options: [],
    status: 'pending', refreshing: false, decidedBy: '', selected: '', outcome: '', earlier: '', revised: false, revision: 1, draftHash: '',
    previewsHash: '', ...extra,
  });
  const payouts = '00000000-0000-4000-8000-000000000003';
  add(payouts, message('demo-photo-payouts', 'photos', false, rel('2026-09-08T11:21:00Z'), '', {
    photos: [{ key: 'url:assets/demo/failed-payouts.png', file: '', url: 'assets/demo/failed-payouts.png', caption: 'Failed payouts by reason', width: 1260, height: 810 }],
    from: `assistant:${payouts}`,
  }));
  add(payouts, message('demo-page-payouts', 'page', false, rel('2026-09-08T11:23:00Z'), '', {
    title: 'Revenue by category', detail: 'preview-revenue', from: `assistant:${payouts}`,
  }));
  add(payouts, message('demo-card-payouts', 'blocker', false, rel('2026-09-08T11:26:00Z'), '', {
    blocker: blocker('demo-draft-payouts', {
      title: 'Reply to the seller about the missing payout?', list: 'support',
      context: ['A seller asked why today\'s payout did not arrive. Their bank rejected the account number on file, so the reply says how to fix it before the next run.'],
      draft: {
        via: 'Gmail', from: 'payouts@example.com', to: 'seller@example.com', replyTo: '', subject: 'Re: Where is my payout?',
        body: 'Hello,\n\nYour bank rejected the account number on file, so today\'s payout did not reach you. Update it in Settings → Payments, and the next payout run will send the money.\n\nThe payouts team',
      },
      options: [
        { id: 'send', label: 'Send', explanation: 'Send this exact message.', recommended: false, risk: '', reason: '', answer: 'approve' },
        { id: 'discard', label: 'Discard', explanation: 'Send nothing.', recommended: false, risk: '', reason: '', answer: 'reject' },
      ],
    }),
  }));
  // A long blocker in the form that the Mac sends (team_phone_cards): who asks, then the agent's words with their
  // line breaks and a link, then one line "- <option>: <what the agent then does>" for each option.
  add(payouts, message('demo-card-merge', 'blocker', false, rel('2026-09-08T11:30:00Z'), '', {
    blocker: blocker('demo-team-merge', {
      list: 'finance', urgent: true, title: 'Merge the payout retry fix now, or wait until the Friday payout run has finished?', sources: [], diff: '',
      context: ['Gumclaw asks you in Antiwork.',
        'The retry fix is ready, and all 212 payout specs pass.\nIt keeps the idempotency key after a timeout, so a second try pays once.\n'
        + 'The Friday run starts at 14:00 UTC and pays about 1,200 sellers.\nA deploy during the run restarts the payout workers once.\n'
        + 'Review it here: [PR 9375: Keep the idempotency key on retry](https://example.com/pull/9375)',
        '- Merge it: I merge the pull request now, watch the deploy and the first hundred payouts, and close this card when the run is clean.\n'
        + '- Wait for the run: I hold the merge until the Friday run ends, then merge it and tell you how the deploy went.\n'
        + '- Split it: I ask the author to split the change into two smaller pull requests and send you both links to review.\n'
        + '- Leave the page: I keep the pull request open and ask you again tomorrow morning with fresh numbers.'],
      options: ['Merge it', 'Wait for the run', 'Split it', 'Leave the page'].map((label, i) => ({ id: `${i}`, label, explanation: '', recommended: i === 0, risk: '', reason: '', answer: 'approve' })),
    }),
  }));
  // A blocker about a pull request: a short body, and the link with the size of the change on a line of its own,
  // which shows as a reference row.
  add(payouts, message('demo-card-fees', 'blocker', false, rel('2026-09-08T11:55:00Z'), '', {
    blocker: blocker('demo-team-fees', {
      list: 'product', title: 'Merge the one-sentence fix of the fees page?', sources: [], diff: '',
      context: ['Gumclaw asks you in Antiwork.',
        'The fees page says the fee is 10% plus 50¢.\nThe checkout takes 10% plus 30¢.\nThe fix changes one sentence of the page.\n'
        + 'Two sellers asked about it this week. The checks are green.\n'
        + '[PR 9381: Correct the fixed fee on the fees page](https://example.com/acme/storefront/pull/9381) +1 −1',
        '- Merge it: I merge the pull request now and tell you when the page shows the new sentence.\n'
        + '- Reword it: I ask you for the words you want, change the pull request and ask you again.\n'
        + '- Build the email: I write an email to the two sellers about the fee and show it to you before it goes.\n'
        + '- Leave the page: I close the pull request and keep the page as it is.'],
      options: ['Merge it', 'Reword it', 'Build the email', 'Leave the page'].map((label, i) => ({ id: `${i}`, label, explanation: '', recommended: i === 0, risk: '', reason: '', answer: 'approve' })),
    }),
  }));
  // Two blockers about a page: a link to a page of the Library, and one to a page that the Library does not list.
  for (const [i, title, line, words] of [
    [0, 'Send the weekly summary to the team?', '[Weekly summary](coconut://page/weekly-summary)', 'The summary now shows the refunds under Highlights.'],
    [1, 'Keep the refund report after this month?', '[Refund report](coconut://page/refund-report)', 'Nobody opened the report in four weeks.'],
  ] as const) {
    add(payouts, message(`demo-card-page-${i}`, 'blocker', false, rel(`2026-09-08T12:0${i}:00Z`), '', {
      blocker: blocker(`demo-team-page-${i}`, {
        list: 'finance', title,
        context: ['Gumclaw asks you in Antiwork.', `${words}\n${line}`],
        options: ['Yes', 'No'].map((label, j) => ({ id: `${j}`, label, explanation: '', recommended: j === 0, risk: '', reason: '', answer: 'approve' })),
      }),
    }));
  }
  const sidekiq = '00000000-0000-4000-8000-000000000004';
  // A long reply of Releases, in several bubbles: a line, a list with its lead-in, a code block and a closing question.
  add('00000000-0000-4000-8000-000000000001', message('demo-long-releases', 'text', false, rel('2026-09-08T11:40:00Z'),
    'Here is the retry fix.\n\nWhat changed:\n- The job keeps its idempotency key after a timeout.\n- A second try reuses the key, so the payment goes out once.\n\n'
    + '```ruby\nkey = payout.idempotency_key ||= SecureRandom.uuid\n```\n\nAll 212 payout specs pass.\n\nShall I open the pull request?'));
  add(sidekiq, message('demo-process-queues', 'process', false, rel('2026-09-08T09:00:00Z'), 'Finished in store · 4s', {
    title: 'bin/rails runner Jobs.queues', detail: 'cd ~/store && bin/rails runner \'Jobs.queues.each { |q| puts "#{q.name} #{q.size}" }\'',
    from: `assistant:${sidekiq}`,
  }));
  add(sidekiq, message('demo-card-webhooks', 'blocker', false, rel('2026-09-08T09:07:00Z'), '', {
    blocker: blocker('demo-webhooks', {
      title: 'Turn off webhooks for the seller\'s endpoint?', list: 'support',
      sources: ['Issue · Webhook retries fill the low queue'],
      context: ['The paused retries go to one seller\'s endpoint, which answers 502. Turning off its webhooks drops the 41 retries for good, and the store emails the seller how to turn them back on.'],
      risk: 'Medium risk', reason: 'The seller gets no sale webhooks until they turn them back on.',
      previews: [{ key: 'url:assets/demo/webhook-answers.png', file: '', url: 'assets/demo/webhook-answers.png', caption: 'Answers of the endpoint, last 24 hours', width: 1260, height: 810 }],
      options: [
        { id: 'off', label: 'Turn off webhooks', explanation: 'Drops the 41 retries and emails the seller.', recommended: true, risk: '', reason: '', answer: 'approve' },
        { id: 'keep', label: 'Keep them paused', explanation: 'The retries start again once the endpoint answers 200.', recommended: false, risk: 'Low risk', reason: 'The low queue keeps the 41 jobs until then.', answer: 'approve' },
      ],
    }),
  }));
};

// The fixture's state is built once, when the first source asks, and not at the top of the module: the top of a data
// module runs before the first frame. The Mac's state is the newest that `sync` read. `useLive` follows the screens.
let demoState: State | undefined;
let liveState: State | undefined;
let useLive = false;
const ensure = (): State => {
  if (useLive) return liveState ?? emptyState();
  if (!demoState) demoState = build();
  return demoState;
};
const emptyState = (): State => ({ zero: null, chats: new Map(), agents: [], waits: [], spaceName: '', counter: 0, mainId: '' });
// The epoch to add to the times of a state.
const zeroOf = (s: State, launch: number): number => s.zero ?? launch;
// The time of a row made here, `at` milliseconds after the launch, in the times of a state.
const localAt = (s: State, at: number): number => (s.zero === null ? at : launchAt + at - s.zero);
// The rows of `outgoing` in the state that the screens read now, in place of the ones it showed before.
const showOutgoing = (chatId: string): void => {
  const s = ensure();
  const chat = s.chats.get(chatId);
  if (!chat || s.zero === null) return;
  const zero = s.zero;
  const rows = (outgoing.get(chatId) ?? []).flatMap((send) => send.rows.map((m) => ({ ...m, at: m.at - zero })));
  chat.messages = [...chat.messages.filter((m) => !m.id.startsWith('out-')), ...rows];
};
// A message that did not go stays under its rows with the reason, in a chat with an agent of the person or a space's.
const notSent = (chatId: string, mine: Outgoing | null | undefined, at: number, error: unknown): void => {
  if (mine) {
    mine.failed = true;
    mine.rows = [...mine.rows, message(`${mine.rows[0]?.id ?? 'out'}-f`, 'activity', false, launchAt + at, `Not sent: ${failed(error)}`)];
  }
  showOutgoing(chatId);
};

// MARK: Changes that show at once

// A change of the person shows before the Mac has it (docs/exact.md, "At once"). Its source changes what the phone shows
// and answers a Change with an id; `commitChange` then sends it. A refusal puts the screen back, and the Change says why
// and where the screen says it (`where`: bar, chat, page or notify; '' for nowhere).
type Change = { id: string; ok: boolean; error: string; where: string };
const toSend = new Map<string, { where: string; send: () => Promise<string> }>();
let changeCount = 0;
// `send` answers '' when the Mac took the change, else why not, and puts the screen back itself.
const later = (where: string, send: () => Promise<string>): Change => {
  changeCount += 1;
  const id = `change-${changeCount}`;
  toSend.set(id, { where, send });
  return { id, ok: true, error: '', where };
};
// A change that is complete on the phone (the demo), and one that the phone refuses before it shows.
const done: Change = { id: '', ok: true, error: '', where: '' };
const refused = (where: string, error = ''): Change => ({ id: '', ok: false, error, where });
// What the Mac's state does not show yet. Each read of the Mac builds the state again (`fromSnapshot`), and each entry
// changes it once more, in the order of the taps, until the state shows it by itself (`apply` answers false) or three
// reads after the Mac took it. Each change owns its entry (the key that `showNow` answers), so a refusal takes back
// only its own change: the screen then shows the Mac's state with the changes that still wait. The demo's state is
// changed once, for good.
const showing = new Map<string, { apply: (s: State) => boolean; left: number }>();
let showCount = 0;
const showNow = (apply: (s: State) => boolean): string => {
  showCount += 1;
  const key = `show-${showCount}`;
  if (apply(ensure()) && useLive) showing.set(key, { apply, left: Infinity });
  return key;
};
const took = (key: string): void => {
  const shown = showing.get(key);
  if (shown) shown.left = 3;
};
// The state of the Mac again, with no change of this phone that the Mac refused.
const rebuild = (): void => {
  const base = latest ?? keptSnap;
  if (useLive && base) liveState = fromSnapshot(base);
};
const putBack = (key: string): void => {
  showing.delete(key);
  rebuild();
};
// The changes of one value of the Mac (the notification settings, the work hours, the model) that wait for it, in the
// order of the taps. The screen shows the value that the Mac last confirmed with each of them; a request builds on that
// value with its own change only, and a refusal drops only its own change.
type Pending<T> = Set<(v: T) => T>;
const withPending = <T>(value: T, pending: Pending<T>): T => [...pending].reduce((v, edit) => edit(v), value);

// MARK: Delivered and Read

// The messages of the person that a task of the Mac held for its next turn at any time this launch, with that task.
const everHeld = new Map<string, string>();
const taken = new Set<string>();

// The newest message that is no notice: the age and the place of the row of a chat.
const newest = (chat: ChatState): number => chat.messages.reduce((t, m) => (m.kind === 'notice' ? t : Math.max(t, m.at)), -Infinity);
// The newest message of the talk of a chat: a blocker and its tap answer do not move its row.
const newestTalk = (chat: ChatState): number => chat.messages.reduce((t, m) => (m.kind === 'notice' || m.quiet ? t : Math.max(t, m.at)), -Infinity);

// The words of a message without its table rows and the dash of a list item; a message that is only a table gives the words of its
// first row.
const untabled = (body: string): string => {
  // A table is a block of pipe lines whose second line is a rule (as `parasOf` reads it); a fenced block stays as it is.
  const lines = body.replace(/\r\n?/g, '\n').split('\n');
  const pipe = (l: string | undefined): boolean => l !== undefined && /^\s*\|/.test(l);
  const rows: string[] = [];
  const kept: string[] = [];
  let fenced = false;
  for (let i = 0; i < lines.length; i++) {
    if (FENCE.test(lines[i])) fenced = !fenced;
    if (fenced || FENCE.test(lines[i])) {
      kept.push(lines[i]);
      continue;
    }
    let j = i;
    while (pipe(lines[j]) && !pipe(lines[i - 1])) j++;
    if (j - i > 1 && /^[\s|:-]+$/.test(lines[i + 1])) {
      rows.push(...lines.slice(i, j));
      i = j - 1;
    } else kept.push(lines[i].replace(/^\s*[-*]\s+/, ''));
  }
  const rest = kept.join('\n').trim();
  if (rows.length === 0) return rest;
  return rest !== '' ? rest : rows[0].split('|').map((c) => c.trim()).filter((c) => c !== '').join(' ');
};

// The line under the name of a chat: the newest text, with 'You: ' for the person's own (ChatRowText). A photo reads as Photo, with its
// caption (MessagePhoto.preview).
const lastLine = (chat: ChatState): string => {
  for (let i = chat.messages.length - 1; i >= 0; i--) {
    const m = chat.messages[i];
    // The Coconut chat shows its last answer, not the person's words. A blocker and its tap answer count only in
    // Inbox.
    if ((chat.coconut && m.mine) || m.quiet) continue;
    const photo = m.kind === 'photos' ? m.photos[m.photos.length - 1] : undefined;
    const text = photo ? (photo.caption === '' ? 'Photo' : `Photo: ${photo.caption}`) : m.kind === 'text' ? untabled(m.body) : '';
    if (text === '') continue;
    // The line is plain text: the bold of a word in the Markdown goes.
    return (m.mine ? 'You: ' : '') + text.replace(/\*\*([^*]+)\*\*/g, '$1').replace(/\s+/g, ' ');
  }
  return 'No messages yet';
};

// The line under the name of a chat (BotRowSubtitle): one fact in bold, then the last message, as the second line of
// Messages. The fact is only about now: Working… while a turn runs. A turn that stopped is a row of its chat where it happened, never a fact of the row (the
// owner, 2026-12-01: a failure of the morning showed "Blocked or failed." all day). A blocker that waits is no fact of a
// row: it counts only in Inbox (the owner, 2026-12-01). `status` is working or idle. A working
// row times its turn (`step`), as BotContactRow does.
const rowOf = (s: State, chat: ChatState, zero: number): Row => {
  const status = chat.run ? 'working' : 'idle';
  const [lead, line] = chat.run ? ['Working…', lastLine(chat)]
    : ['', lastLine(chat)];
  const at = newestTalk(chat);
  return {
    // One row is one chat: an agent's main chat is titled by the agent, a further one by its topic with
    // the agent's name under it (`agent`). So is a space agent's.
    id: chat.id, kind: chat.kind, title: chat.label,
    agent: (chat.kind === 'agent' && chat.id !== chat.agentId) || isAgentThread(chat) ? chat.agentName : '',
    lead, line, status,
    // A muted chat counts no unread: no badge, and it does not move up.
    active: chat.run !== null, unread: chat.muted === true ? 0 : chat.unread, at: Number.isFinite(at) ? zero + at : zero, empty: !Number.isFinite(at),
    step: status === 'working' && chat.run ? zero + (chat.run.turnAt ?? chat.run.startedAt) : 0,
    canDelete: (chat.kind === 'agent' && !chat.coconut) || hasThreads(chat),
  };
};

// The agents with the newest chat first: the picker lists them so, and the first is where a message goes by default.
// An archived chat does not count, as in AgentChats.activity.
const ordered = (s: State): Agent[] => {
  const latest = (p: Agent): number => Array.from(s.chats.values()).filter((c) => c.agentId === p.id && !c.archived).reduce((t, c) => Math.max(t, newest(c)), -Infinity);
  return [...s.agents].sort((a, b) => latest(b) - latest(a) || (a.name < b.name ? -1 : 1));
};

// MARK: The Mac's state

// The parts of the Mac's state (`GET /v1/state` with recent content) that are read here.
interface LvOption { id: string; label: string; explanation: string; answer: string; risk?: string | null; risk_level?: string | null; task?: string | null; task_hash?: string | null }
interface LvBot {
  id: string; name: string; avatar: string; archived: boolean; pinned: boolean; project?: boolean; profile: string; status: string;
  unread_count: number; chat_of?: string | null; chat_title?: string | null; last_read_message_id?: string | null; notifications?: boolean;
  coconut?: boolean; project_key?: string | null; chats?: boolean;
}
// An agent is every live bot of this Mac that is no chat (no `chat_of`, not archived), each agent folder's own and the
// The harness home's. The flagged bot is named Coconut, and the home's agent Personal (the Mac may name it "New chat").
const agentNameOf = (b: LvBot): string => (b.coconut === true ? 'Coconut' : b.project_key === 'personal' ? 'Personal' : b.name);
interface LvReference { message_id: string; text: string; author: string; role: string; document_id?: string | null }
interface LvNotice { ok: boolean; command?: string | null; label?: string | null; place?: string | null; duration?: string | null; exit_code?: number | null; output?: string | null }
interface LvMessage {
  id: string; bot_id: string; task_id: string | null; kind: string; role: string; text: string; created_at: string; decision_id: string | null;
  artifact_id: string | null; streaming?: boolean; sender_bot_id?: string | null; recipient_bot_ids?: string[] | null; thread_id?: string | null;
  reply_to?: LvReference | null; work_context?: { id: string; title: string } | null; reaction_event?: unknown; process_notice?: LvNotice | null;
  document_id?: string | null; reactions?: string[] | null;
}
// A message that a task holds for its next turn (message_queue.py): absent when none waits.
interface LvQueued { id: string; text: string; created_at: string; attachment_ids?: string[] | null; state: string; can_steer?: boolean }
// The chat of a task is `conversation_bot_id`, but a task that another agent sent stays in the chat of its own agent
// (AgentTask.chatBotId).
interface LvTask {
  id: string; bot_id: string; status: string; title: string | null; created_at: string; updated_at: string; phase?: string | null; phase_detail?: string | null;
  phase_started_at?: string | null; turn_started_at?: string | null; queued_messages?: LvQueued[] | null; conversation_bot_id?: string | null; source_bot_id?: string | null; scheduled_at?: string | null;
  source_task_id?: string | null; parent_task_id?: string | null;
}
interface LvDecision extends RawDecision {
  bot_id: string; created_at: string; revision: number; options: LvOption[]; task_id?: string | null; inbox_deferred_at?: string | null;
  inbox_swipe_id?: string | null;
}
interface LvArtifact { id: string; title: string; preview: string; kind?: string; status?: string; url?: string | null }
// An issue or a pull request of the inbox of the member, as GitHub has it (docs/issues.md), a checkbox of the task list
// of its body, and a comment.
interface LvIssueTask { index: number; text: string; checked: boolean }
interface LvIssue {
  id: string; repo: string; number: number; url: string; pull_request: boolean; title: string; body: string; tasks: LvIssueTask[]; state: string;
  labels: string[]; assignees: string[]; author: string; comments: number; created_at: string; updated_at: string;
}
interface LvIssueComment { id: number | string; author: string; body: string; url: string; created_at: string }
// `has.issues`, `issues` and `issues_fault`: the inbox of the member (docs/issues.md). An older Mac sends none of them.
interface Snapshot { server_time: string; cursor: number; model: string | null; bots: LvBot[]; messages: LvMessage[]; tasks: LvTask[]; decisions: LvDecision[]; artifacts: LvArtifact[]; space_name?: string; titles?: Record<string, string>; spaces?: LiveSpace[]; device?: string; has?: { issues?: boolean }; issues?: LvIssue[]; issues_fault?: string }
// An answer of `GET /v1/updates` (X-Coconut-Updates 4): the changes after `after` up to `cursor`, or
// a whole state in `reset` when the Mac cannot list them.
interface Page {
  after: number;
  cursor: number;
  server_time: string;
  reset?: Snapshot;
  bots?: LvBot[];
  tasks?: LvTask[];
  messages?: LvMessage[];
  removed_messages?: string[];
  decisions?: LvDecision[];
  artifacts?: LvArtifact[];
  collection_deltas?: boolean;
  removed_decisions?: string[];
  removed_artifacts?: string[];
  settings_changed?: boolean;
  documents_changed?: boolean;
  business_changed?: string[];
  team_changed?: boolean;
  team_messages_changed?: string[];
  team_directs_changed?: unknown[];
  team_bot_directs_changed?: unknown[];
  team_typing_changed?: string[];
  // The whole inbox of the member, when the cursor moved (docs/issues.md).
  has_issues?: boolean;
  issues?: LvIssue[];
  issues_fault?: string;
}

// MARK: Spaces

// The space agents of each active space of the Mac (GET /v1/team/rooms), read with the state and again when the Mac
// says that a space changed. A space has no chat of people: people write to people in Messages.
// The reactions on a message of a direct chat with a space agent: one item for each emoji, `mine` when the person has it.
interface LvReaction { emoji: string; mine: boolean }
const reactionView = (r?: LvReaction[] | null): { reactions: string[]; chosen: string[] } => ({
  reactions: (r ?? []).map((x) => x.emoji), chosen: (r ?? []).filter((x) => x.mine).map((x) => x.emoji),
});
interface LvTeamBot { id: string; name: string; this_mac?: boolean; direct?: boolean }
// A chat with a space agent of the list of the spaces (`bot_directs`): one with a message that shows. `typing` of a chat with
// an agent is the seconds left of the agent's typing sign, which its Mac writes while a turn runs (docs/team-log.md, rule
// 12 of the section on the Mac without a person), or null.
interface LvDirectSummary { member: string; member_name: string; bot?: string; bot_name?: string; unread: number; typing?: number | null }
// `direct_files`: the chats with its agents take photos and files (a phone member of a space).
// `members`: the other members of the space, by name (the service leaves out the reader); `bot_only` marks an agent.
interface LvMember { member?: string; name: string; this_mac?: boolean; bot_only?: boolean }
interface LvRoom { room: string; name: string; state: string; members?: LvMember[]; bots?: LvTeamBot[]; bot_directs?: LvDirectSummary[]; direct_files?: boolean }
// `people`: the other members of the space, for Reassign (a space whose Mac names no members has none).
interface LiveSpace { space: string; name: string; people: string[]; directs: LiveDirect[] }
// A direct chat of this Mac's person with a space agent that runs on another Mac (docs/team-log.md, "Direct chat with an
// agent"). `other` is its space bot ID. Its route is /v1/team/rooms/<room>/directs/<other>.
// `card` is `ask` for the ask of a blocker and `answer` for the option that the person tapped (only with `thread`).
interface LvDirectMessage {
  id: string; first: number; this_mac: boolean; text: string; created_at: string; card?: string | null; reply?: { this_mac: boolean; text: string } | null;
  // The message that this one answers: a reply to a blocker names its question, the ID of the blocker.
  reply_to?: string | null;
  reactions?: LvReaction[] | null;
  // The photos and files of the message, from a Mac that takes them in this chat (`direct_files` of the space).
  files?: Array<{ id: string; name: string; type: string | null; size: number; width: number | null; height: number | null }> | null;
}
// A chat with a space agent of `GET <chat>/threads`, newest first.
// `typing`: the seconds left of the agent's sign in this chat; `card`: true for a blocker chat, false for
// a chat about a page, absent from an older Mac.
// `changed` (a Mac from 2026-12-07 on) differs whenever a message of the chat or a reaction on one does.
interface LvThread { id: string; title: string | null; unread: number; typing?: number | null; card?: boolean; archived?: boolean; changed?: string }
// One chat with a space agent. A Mac with chats names each of them
// (`thread`: `main` or the ID that the person started, `title` its first line); an older Mac has one ('').
interface LiveDirect {
  id: string; space: string; other: string; name: string; unread: number; messages: LvDirectMessage[]; thread: string; title: string;
  typing: boolean; files?: boolean; blockerChat?: boolean;
  // The `changed` of the Mac's list when the phone read these messages.
  changed?: string;
}
let liveSpaces: LiveSpace[] = [];
const SPACE_PAGE = 50;
// The demo's space agent, by the id that `openDirect` opens for the space bot ID `t-gumroad-gumclaw`.
const DEMO_SPACE_AGENT = 'dm-t-gumroad-gumclaw';
// A chat with a space agent: `dm-<team bot ID>` (`t-<room>-<entry>`), and a further one `dm-<team bot ID>-<thread>`.
const threadChatId = (agent: string, thread: string): string => (thread === '' || thread === 'main' ? `dm-${agent}` : `dm-${agent}-${thread}`);
// The chats that the person deleted (archived on this Mac): the list of the Mac leaves them out, so the phone
// keeps each one for Restore until the list has it again.
const archivedThreads = new Map<string, LiveDirect>();
// The original chat with a space agent, which stands for the agent (the pencil's menu, a link of a page).
// A chat with a space agent on a Mac with chats: Delete archives it on that Mac.
const hasThreads = (c: ChatState): boolean => c.kind === 'direct' && c.directAgent !== undefined && (c.thread ?? '') !== '';
const isAgentMain = (c: ChatState): boolean => c.kind === 'direct' && c.id.startsWith('dm-t-') && !isAgentThread(c);
// A further chat with a space agent, which the person started.
const isAgentThread = (c: ChatState): boolean => c.kind === 'direct' && c.thread !== undefined && c.thread !== '' && c.thread !== 'main';
// A blocker chat: a further chat with a space agent that Reply in chat of a blocker started. The Mac marks it
// (`card`), and its title is its name; `card: false` is a chat about a page. A Mac that sends no mark keeps the
// old rule: the first message (the chat is the entry ID of that message) is the person's answer to an ask
// of the agent, so it quotes the ask, whose first line is the blocker's title. '' for any other chat, and for one
// whose first message is older than the page that the phone read.
const blockerTitleOf = (c: ChatState): string => {
  if (c.blockerChat !== undefined) return c.blockerChat ? c.title : '';
  const first = isAgentThread(c) ? c.messages.find((m) => m.entry === c.thread) : undefined;
  return first && first.mine && first.quote !== '' && first.quoteAuthor === c.agentName ? first.quote : '';
};
const named = (c: ChatState): ChatState => {
  const blocker = blockerTitleOf(c);
  return blocker === '' ? c : { ...c, title: blocker, label: blocker };
};
// A blocker chat waits for nothing when its newest message is the agent's, nothing of it is unread, the agent
// does not work, and no blocker in it waits in Inbox. Then leaving it closes it (`closeBlockerChat`).
// An agent that asks again with the key of its blocker changes that blocker, so of the asks with the title of pending
// blockers only the newest ones, one for each blocker, wait; an older form of the ask waits for nothing. A blocker of a Mac
// without a person waits by its entry: its ask in the chat, or a reply of this phone to it.
const settled = (s: State, c: ChatState): boolean => {
  const refs = new Set(s.waits.map((w) => w.ref));
  const last = [...c.messages].reverse().find((m) => !m.quiet && m.kind !== 'notice');
  const titles = s.waits.map((w) => blockerIn(s, w.ref)?.blocker).filter((d) => d?.status === 'pending').map((d) => d?.title.trim() ?? '');
  const asked = [...s.chats.values()].filter((d) => d.kind === 'direct' && d.id.startsWith('dm-t-'))
    .flatMap((d) => d.messages).filter((m) => m.kind === 'asked').sort((a, b) => b.at - a.at);
  const waiting = new Set(asked.filter((m, i) => titles.filter((t) => t === m.title.trim()).length
    > asked.slice(0, i).filter((n) => n.title.trim() === m.title.trim()).length));
  return !!last && !last.mine && c.unread === 0 && !c.run && !(useLive && directOf(c.id)?.typing)
    && !c.messages.some((m) => waiting.has(m) || refs.has(m.entry ?? ''))
    && !(useLive && directOf(c.id)?.messages.some((m) => m.this_mac && refs.has(m.reply_to ?? '')));
};

// False while no read of the spaces ended. A read ends only after all its requests, so a read that failed, or that a new
// round let go, leaves the spaces as they were; the next round then reads them again, also with no space change.
let spacesRead = false;
// The requests of one read of the spaces go side by side, at most SPACE_READS at once (the tunnel was checked with eight
// at once: docs/exact.md, "Requests side by side"). Each caller waits for a free place.
const SPACE_READS = 6;
type Ask = (method: string, path: string) => Promise<Reply>;
const askingAtMost = (mac: Tunnel, most: number): Ask => {
  let active = 0;
  const waiting: Array<() => void> = [];
  return async (method, path) => {
    while (active >= most) await new Promise<void>((resolve) => waiting.push(resolve));
    active += 1;
    try {
      return await mac.request(method, path, headers(method));
    } finally {
      active -= 1;
      waiting.shift()?.();
    }
  };
};
// Reads of the spaces apply in the order that they started: an older read that ends after a newer one changes nothing.
let spaceReads = 0;
let spacesApplied = 0;
// One read of the spaces runs at a time, and at most one follows it: each event, send or page link that asks for a read
// while one runs waits for it, and the first of them to go on starts the next read, which the others join. Each caller
// awaits and starts in its own answer, where Exact lets the tunnel send. A read that a write made void (readSpacesNow
// answers false) is read again once, in the same run.
let spacesRunning: Promise<void> | null = null;
const readSpaces = async (mac: Tunnel): Promise<void> => {
  const asked = spacesRunning;
  if (asked) {
    await asked.catch(() => undefined);
    // Another caller started a read after this one asked: it sees this caller's changes too.
    if (spacesRunning) return spacesRunning;
  }
  spacesRunning = (async () => {
    if (!(await readSpacesNow(mac))) await readSpacesNow(mac);
  })().finally(() => {
    spacesRunning = null;
  });
  return spacesRunning;
};
// All the requests of a batch end before the batch answers, also when one fails, so no request of a read runs on
// after the read ends; then the first failure, if any, is the answer.
const allEnded = async <T>(work: Array<Promise<T>>): Promise<T[]> => {
  const ended = await Promise.allSettled(work);
  const failure = ended.find((e): e is PromiseRejectedResult => e.status === 'rejected');
  if (failure) throw failure.reason;
  return ended.map((e) => (e as PromiseFulfilledResult<T>).value);
};
// False when a write that the Mac took after the read started made it void.
const readSpacesNow = async (mac: Tunnel): Promise<boolean> => {
  spacesRead = false;
  const from = pairing;
  const started = ++spaceReads;
  // `X-Coconut-Team: direct` asks for the direct chats.
  const reply = await mac.request('GET', '/v1/team/rooms', headers('GET', { 'X-Coconut-Team': 'direct' }));
  // A refusal (404 of a Mac without spaces) means no spaces. A failure of the Mac (5xx) leaves the spaces as they were,
  // also those of the cache, and the next read asks again.
  if (reply.status !== 200) {
    if (reply.status < 500 && started > spacesApplied) [liveSpaces, spacesRead, spacesApplied] = [[], true, started];
    return true;
  }
  const spaces = (((await jsonOf(reply)) as { rooms?: LvRoom[] }).rooms ?? []).filter((r) => r.state === 'active');
  const ask = askingAtMost(mac, SPACE_READS);
  // The deleted chats of this read, which apply with its spaces.
  const archived = new Map<string, LiveDirect | null>();
  // A list of chats that failed in this read: the read applies, but counts as no read, so the next sync reads again.
  const failed = { list: false };
  // The spaces, their agents and their chats keep the order of the Mac's lists, whichever answer comes first.
  const listed: LiveSpace[] = await allEnded(spaces.map(async (r) => ({
    space: r.room, name: r.name, people: [...new Set((r.members ?? []).filter((m) => !m.bot_only && !m.this_mac).map((m) => m.name))],
    directs: await directsOf(ask, r, archived, failed),
  })));
  // A read that started before a write that the Mac took (`wrote`) could undo it on the screen: it changes nothing, and
  // readSpaces reads once more (the update poll can have taken the write's event already).
  if (started <= spacesWritten) return false;
  if (started < spacesApplied) return true;
  spacesApplied = started;
  for (const [id, kept] of archived) {
    if (kept) archivedThreads.set(id, kept);
    else archivedThreads.delete(id);
  }
  liveSpaces = listed;
  // A space that the Mac left is no longer the name of Home.
  if (from === pairing && macSpace !== '' && !listed.some((l) => l.name === macSpace)) {
    macSpace = '';
    // The snapshot that the phone saves holds the name too.
    if (latest) latest.space_name = '';
  }
  spacesRead = !failed.list;
  return true;
};

// The newest read of the spaces that started before the last write of a chat that the Mac took (a send, a new chat, a
// Delete or a Restore of a chat).
let spacesWritten = 0;
const wrote = (): void => {
  spacesWritten = spaceReads;
};
// A message that the Mac took goes into the chat of the thread that its answer names. An answer that names no thread
// (an older Mac, or a send that named none) waits for a read of the spaces.
const tookMessage = async (direct: LiveDirect, made: { thread?: string; message?: LvDirectMessage }): Promise<void> => {
  wrote();
  const message = made.message;
  const into = made.thread && message?.id
    ? liveSpaces.flatMap((t) => t.directs).find((d) => d.space === direct.space && d.id === threadChatId(direct.other, made.thread ?? ''))
    : undefined;
  if (!into || !message) {
    await readSpaces(tunnel as Tunnel).catch(() => undefined);
    return;
  }
  if (!into.messages.some((m) => m.id === message.id)) into.messages = [...into.messages, message];
};

// The direct chats of a space: each space agent that answers direct messages, and each chat with one that has messages,
// with the newest page of those messages. An older Mac can still list a chat of two people (`directs`): it shows nowhere.
const directsOf = async (ask: Ask, r: LvRoom, archived: Map<string, LiveDirect | null>, failed: { list: boolean }): Promise<LiveDirect[]> => {
  const found = new Map<string, LiveDirect>();
  const add = (other: string, name: string, unread: number, typing = false): void => {
    const known = found.get(other);
    if (known) Object.assign(known, { unread, typing });
    else found.set(other, { id: threadChatId(other, ''), space: r.room, other, name, unread, messages: [], thread: '', title: '', typing, files: r.direct_files === true });
  };
  for (const b of (r.bots ?? []).filter((b) => b.direct === true && !b.this_mac).sort((a, b) => a.name.localeCompare(b.name))) add(b.id, b.name, 0);
  for (const d of r.bot_directs ?? []) if (d.bot) add(d.bot, d.bot_name ?? d.member_name, d.unread ?? 0, (d.typing ?? 0) > 0);
  const talked = new Set((r.bot_directs ?? []).map((d) => d.bot ?? ''));
  const more = await allEnded([...found.values()].filter((d) => talked.has(d.other)).map(async (d): Promise<LiveDirect[]> => {
    const base = `/v1/team/rooms/${encodeURIComponent(r.room)}/directs/${encodeURIComponent(d.other)}`;
    // A space agent: each chat that the list of the Mac has. A list that fails keeps the chats of this agent that the
    // phone holds, and the next sync reads the spaces again (`failed`). The deleted chats come too, marked `archived`,
    // and the phone keeps each one for Restore.
    const listed = await ask('GET', `${base}/threads?archived=include`);
    if (listed.status !== 200) {
      failed.list = true;
      const held = liveSpaces.find((l) => l.space === r.room)?.directs.filter((h) => h.other === d.other) ?? [];
      Object.assign(d, held.find((h) => h.id === d.id) ?? {});
      return held.filter((h) => h.id !== d.id);
    }
    d.thread = 'main';
    d.unread = 0;
    const chats = await allEnded((((await jsonOf(listed)) as { threads?: LvThread[] }).threads ?? []).map(async (t): Promise<LiveDirect | null> => {
      // Deleted chats needs only the title of a deleted chat, so its messages load after Restore.
      if (t.archived === true) {
        archived.set(threadChatId(d.other, t.id), { ...d, id: threadChatId(d.other, t.id), thread: t.id, title: t.title ?? '', unread: 0, typing: false, blockerChat: t.card, messages: [] });
        return null;
      }
      const into = t.id === 'main' ? d : { ...d, id: threadChatId(d.other, t.id), thread: t.id, title: t.title ?? '' };
      // A Mac that names the typing of each chat; an older Mac names only the agent's (`bot_directs`).
      into.typing = t.typing !== undefined ? (t.typing ?? 0) > 0 : d.typing;
      into.unread = t.unread ?? 0;
      into.blockerChat = t.card;
      // The messages that the phone holds stay while the Mac's `changed` and unread count are those of its copy: only a
      // chat that changed asks for its page. A Mac without `changed` gets every page, as before.
      const had = liveSpaces.find((l) => l.space === r.room)?.directs.find((h) => h.id === into.id);
      const same = t.changed !== undefined && !!had && had.messages.length > 0 && had.changed === t.changed && had.unread === into.unread;
      into.messages = same && had ? had.messages : await threadMessages(ask, base, t.id, into.id);
      // A page that failed keeps the old messages (threadMessages) and no `changed`, so the next read asks again.
      into.changed = same || !had || into.messages !== had.messages ? t.changed : undefined;
      archived.set(into.id, null);
      return into === d ? null : into;
    }));
    return chats.filter((c): c is LiveDirect => c !== null);
  }));
  return [...found.values(), ...more.flat()];
};
// The newest page of one chat with a space agent. A page that fails keeps the messages that the phone had for that chat
// (also those of the cache), only of the same thread: `main` and the one chat of a Mac without chats share an id.
const threadMessages = async (ask: Ask, base: string, thread: string, id: string): Promise<LvDirectMessage[]> => {
  const page = await ask('GET', `${base}/messages?limit=${SPACE_PAGE}${thread === '' ? '' : `&thread=${encodeURIComponent(thread)}`}`);
  if (page.status === 200) return ((await jsonOf(page)) as { messages?: LvDirectMessage[] }).messages ?? [];
  const had = directOf(id);
  return had?.thread === thread ? had.messages : [];
};
const directOf = (chatId: string): LiveDirect | undefined => liveSpaces.flatMap((t) => t.directs).find((d) => d.id === chatId) ?? archivedThreads.get(chatId);
// The chat that a write names: none on a Mac without chats.
const threadOf = (d: LiveDirect): { thread?: string } => (d.thread === '' ? {} : { thread: d.thread });
// A message of a direct chat as a row. The ask of a blocker is a quiet blocker row (`asked`: its first line is the
// title, the rest under it), and the option that the person tapped one small line under it (`chose`).
const CHOSE = 'Chose: ';
const SEAT = /^(Coconut, for [^:\n]{1,80}): /;
const directRow = (d: LiveDirect, m: LvDirectMessage, at: number): Msg => {
  const id = `${d.id}-${m.id}`;
  if (m.card === 'ask') {
    const [title, ...rest] = m.text.split('\n');
    return message(id, 'asked', false, at, rest.join('\n').trim(), { title: title.trim(), author: d.name, quiet: true, entry: m.id });
  }
  if (m.card === 'answer') return message(id, 'chose', true, at, m.text.startsWith(CHOSE) ? m.text.slice(CHOSE.length) : m.text, { quiet: true, entry: m.id });
  // A message that answers another one quotes its first line, as a reply to a blocker does.
  const quote = { ...(m.reply ? { quote: m.reply.text.split('\n')[0], quoteAuthor: m.reply.this_mac ? 'You' : d.name } : {}), ...reactionView(m.reactions) };
  // A message that the Coconut agent wrote for the person (team_directs.team_seat) names it over the bubble.
  const seat = m.this_mac ? SEAT.exec(m.text) : null;
  if (seat) return message(id, 'text', true, at, m.text.slice(seat[0].length), { author: seat[1], entry: m.id, ...quote });
  // An agent's message that is one Markdown image of a web address is a photo, as in an agent chat. A Mac without a person
  // keeps no file of the Mac (`coconut-file://`): such a line stays text.
  const photo = m.this_mac || m.reply ? null : photoIn(m.text);
  if (photo && photo.address.startsWith('https:')) {
    return message(id, 'photos', false, at, '', { author: d.name, entry: m.id, photos: [photoRef(photo.address, photo.caption)], from: `assistant ${d.other}` });
  }
  return message(id, 'text', m.this_mac, at, m.text, { author: m.this_mac ? '' : d.name, entry: m.id, ...quote });
};
// The photos of a chat with a space agent: the files that the phone can make a tile of (FileRules.isImageName).
const PHOTO_TYPE = /^image\/(png|jpe?g|gif|webp|hei[cf])$/i;
// The route of each photo of a chat with a space agent, by its file key: the phone loads it from there (fetchPhoto).
const directPaths = new Map<string, string>();
// The route and the name of each other file of a chat with a space agent, by the id of its row (openFile).
const directFiles = new Map<string, { path: string; name: string }>();
// A message of a direct chat with its files: its words, one row of its photos, and a blocker for each other file.
const directRows = (d: LiveDirect, m: LvDirectMessage, at: number): Msg[] => {
  const files = m.files ?? [];
  if (files.length === 0) return [directRow(d, m, at)];
  const base = `/v1/team/rooms/${encodeURIComponent(d.space)}/directs/${encodeURIComponent(d.other)}/messages/${encodeURIComponent(m.id)}/files/`;
  const pictures = files.filter((f) => PHOTO_TYPE.test(f.type ?? '') || IMAGE_NAME.test(f.name));
  // The words of an agent's photo are its caption (`caption` of POST /v1/gateway/files), under the photo and not a
  // bubble of their own, so photos that the agent sends one after another stay one row. Long words stay a bubble.
  const caption = !m.this_mac && pictures.length > 0 && !m.card && m.text.length <= 300 && !m.text.includes('\n') ? m.text : '';
  const photos = pictures.map((f, i): PhotoRef => {
    const file = `d${m.id}${f.id}`;
    directPaths.set(file, base + encodeURIComponent(f.id));
    return { key: `file:${file}`, file, url: '', caption: i === 0 ? caption : '', width: f.width ?? 0, height: f.height ?? 0 };
  });
  const author = m.this_mac ? '' : d.name;
  return [
    ...(m.text === '' || caption !== '' ? [] : [directRow(d, m, at)]),
    ...(photos.length === 0 ? [] : [message(`${d.id}-${m.id}-p`, 'photos', m.this_mac, at, '', { author, entry: m.id, photos, from: m.this_mac ? 'user' : `assistant ${d.other}` })]),
    ...files.filter((f) => !pictures.includes(f)).map((f) => {
      const id = `${d.id}-${m.id}-${f.id}`;
      directFiles.set(id, { path: base + encodeURIComponent(f.id), name: f.name });
      return message(id, 'artifact', m.this_mac, at, bytesText(f.size), { author, entry: m.id, title: f.name });
    }),
  ];
};

// The values of `updates` over those of `values`, by id: a known one in its place, a new one at the end.
const merge = <T extends { id: string }>(updates: T[], values: T[]): T[] => {
  const places = new Map(values.map((v, i) => [v.id, i]));
  const result = [...values];
  for (const value of updates) {
    const at = places.get(value.id);
    if (at === undefined) {
      places.set(value.id, result.length);
      result.push(value);
    } else {
      result[at] = value;
    }
  }
  return result;
};

// The state after a page of updates, as StateUpdates.applying makes it, or null when the page does not follow it.
const applying = (page: Page, snap: Snapshot): Snapshot | null => {
  if (page.after !== snap.cursor) return null;
  if (page.reset) return page.reset.cursor === page.cursor ? page.reset : null;
  if (page.cursor < page.after) return null;
  const next: Snapshot = { ...snap, cursor: page.cursor, server_time: page.server_time };
  if (page.bots) next.bots = page.bots;
  if (page.tasks) next.tasks = merge(page.tasks, snap.tasks);
  if (page.messages || page.removed_messages?.length) {
    // The messages stay in the order they came: `fromSnapshot` orders the messages of each chat, and a sort of every
    // message of the Mac on each page cost the phone's time.
    const gone = new Set(page.removed_messages ?? []);
    next.messages = merge(page.messages ?? [], snap.messages).filter((m) => !gone.has(m.id));
  }
  if (page.collection_deltas) {
    const blockers = new Set(page.removed_decisions ?? []);
    const files = new Set(page.removed_artifacts ?? []);
    next.decisions = merge(page.decisions ?? [], snap.decisions).filter((d) => !blockers.has(d.id));
    next.artifacts = merge(page.artifacts ?? [], snap.artifacts).filter((a) => !files.has(a.id));
  } else {
    if (page.decisions) next.decisions = page.decisions;
    if (page.artifacts) next.artifacts = page.artifacts;
  }
  if (page.has_issues !== undefined) next.has = { ...snap.has, issues: page.has_issues };
  if (page.issues) next.issues = page.issues;
  if (page.issues_fault !== undefined) next.issues_fault = page.issues_fault;
  return next;
};

// The decisions of the Mac's state, for the writes: a blocker's options and revision.
const blockerRows = new Map<string, LvDecision>();
// The messages of the Mac that the search leaves out (OmniSearch.localMessages): one that streams, and one of another
// kind than text, which its row may still show as words.
const unsearched = new Set<string>();

const chatOf = (task: LvTask): string => (task.source_bot_id ? task.bot_id : task.conversation_bot_id ?? task.bot_id);
// The messages that the tasks of a chat hold for the next turn, in the order of the tasks and then of their delivery.
const heldOf = (tasks: LvTask[], chatId: string): Held[] => tasks.flatMap((task) => (chatOf(task) !== chatId ? [] : (task.queued_messages ?? []).map((q): Held => ({
  id: q.id, task: task.id, text: q.text, files: q.attachment_ids ?? [], state: q.state === 'steering' ? 'steering' : 'queued',
}))));
// A model id as a name: claude-opus-5-5 is Claude Opus 5.5.
const modelName = (id: string): string => id.split('-').reduce((name, part) => {
  if (/^\d+$/.test(part) && /\d$/.test(name)) return `${name}.${part}`;
  return `${name}${name === '' ? '' : ' '}${/^\d/.test(part) ? part : part.slice(0, 1).toUpperCase() + part.slice(1)}`;
}, '');

// The models of the demo: the fixture's, which `/model` and `/effort` change in memory. A space has no model to choose
// (`main_agent` of `has` is false, and GET /v1/state/settings sends no `model_catalog`).
// The time on the Mac of the last read of its settings: they are read again at most once a
// minute, and at once when an update says that they changed. `settingsGot`: a read of this pairing answered.
let settingsAt = -Infinity;
let settingsGot = false;
let demoCatalog: Catalog | null = null;
const catalogNow = (): Catalog | null => {
  if (useLive) return null;
  if (!demoCatalog) demoCatalog = { default: { ...fx.model_catalog.default }, models: fx.model_catalog.models };
  return demoCatalog;
};
const entryOf = (catalog: Catalog, s: Selection): CatalogModel | undefined => catalog.models.find((m) => m.id === s.model && m.provider === s.provider);
// A model in the Model menu: its provider and its id, as ModelCatalogEntry.selectionKey.
const keyOf = (m: { provider: string; id: string }): string => `${m.provider}\u001f${m.id}`;
// The name of the model of a chat, as the working line shows it: the demo's default.
const modelOfChat = (): string => {
  const catalog = catalogNow();
  const selection = catalog?.default;
  if (!selection) return '';
  return (catalog ? entryOf(catalog, selection)?.name : undefined) ?? modelName(selection.model);
};
// ModelPresentation.effortName, in plain words: none is Off, low is Low, xhigh is Extra high.
const EFFORTS: Record<string, string> = { none: 'Off', xhigh: 'Extra high', max: 'Maximum' };
const effortName = (effort: string): string => EFFORTS[effort] ?? effort.slice(0, 1).toUpperCase() + effort.slice(1);

// The text of a message of files alone: the Mac needs a text for each message, and the chat does not show this one
// (AttachmentOnly).
const ATTACHMENT_ONLY = '[attachment]';
// The epoch of the launch, which the screens give with each read: a time of the contract is from the launch.
let launchAt = 0;
// A message that this phone sends to a chat of the Mac, from Send until a state of the Mac shows it: its rows, at times
// since 1970 (the words and a row for each file, and why it failed), its text as the Mac keeps it, and the ids of the
// chat's messages with that text when it was sent. The Mac answers a message with its task, not the message, so a
// state shows the message when it has a message of the person with that text and a new id. Each state shows the rows
// of the sends that it does not show yet after its own rows. A failure stays until the next send of the chat, and a
// send that went and that two states do not show goes with the third (`states`). `id` names its row in the queue, and
// `files` counts its files.
interface Outgoing { id: string; rows: Msg[]; text: string; files: number; before: Set<string>; went: boolean; states: number; failed: boolean }
const outgoing = new Map<string, Outgoing[]>();
// The messages to a space agent that its Mac accepted and that no read of the chat holds yet.
const accepted = (chatId: string): Outgoing[] => (outgoing.get(chatId) ?? []).filter((o) => o.went);
// The number of the last send, for the ids of its rows (`out-<n>`). Each state of the Mac counts its own rows from 0
// again, and the rows of a send outlive states.
let sends = 0;
const shows = (snap: Snapshot, chatId: string, send: Outgoing): boolean => snap.messages.some((m) =>
  m.bot_id === chatId && m.role === 'user' && m.kind === 'text' && m.text.trim() === send.text && !send.before.has(m.id));
// A message that shows and has yet to go, by its chat: what `queueMessage` took for `sendMessage`, and its rows in a
// chat of the Mac. `at` is from the launch.
// `reply` is the message that it answers: its ID in an agent's chat, its entry in a chat with a space agent, or empty.
const unsent = new Map<string, { words: string; files: PickedFile[]; photos: string[]; at: number; send: Outgoing | null; reply: string }>();

// The messages of a chat that it shows (TranscriptPresentation.visibleMessages, see GENERIC_PROGRESS).
const visible = (messages: LvMessage[], artifacts: Map<string, LvArtifact>): LvMessage[] => {
  // The tasks whose agent gave a real result: a generic "Done" of theirs says nothing more.
  const answered = new Set<string>();
  for (const o of messages) {
    if (o.task_id && o.role === 'assistant' && ['text', 'artifact', 'decision'].includes(o.kind) && o.text !== '' && !isLabel(o.text, GENERIC_DONE)) {
      answered.add(`${o.task_id} ${o.sender_bot_id ?? o.bot_id}`);
    }
  }
  return messages.filter((m) => {
    const text = m.text.trim();
    if (m.streaming && (text === '' || '[SILENT]'.startsWith(text))) return false;
    if (m.kind === 'decision' && m.decision_id && blockerRows.get(m.decision_id)?.status === 'replied') return false;
    if (m.reaction_event) return false;
    if (['text', 'bot_exchange'].includes(m.kind) && (m.role === 'assistant' || !!m.sender_bot_id) && !m.decision_id && !m.artifact_id && text === '[SILENT]') return false;
    if (m.role === 'system' && !m.decision_id && !m.artifact_id && !(m.recipient_bot_ids ?? []).length && !m.streaming
      && (['policy.updated', 'settings.updated'].includes(m.kind) || (m.kind === 'activity' && !m.task_id && !m.thread_id && text === LEGACY_SETTINGS))) return false;
    const completion = m.kind === 'activity' || (m.kind === 'text' && m.role === 'assistant' && !m.decision_id && !(m.recipient_bot_ids ?? []).length && !m.streaming);
    if (completion && m.task_id && isLabel(m.text, GENERIC_DONE) && answered.has(`${m.task_id} ${m.sender_bot_id ?? m.bot_id}`)) return false;
    if (m.kind === 'activity') return !isLabel(m.text, GENERIC_PROGRESS);
    if (m.kind === 'text' && text === '') return false;
    if (m.kind === 'text' && m.role === 'user' && text === ATTACHMENT_ONLY) return false;
    // Older workers saved the answer of a task twice: as its result and as a message.
    const artifact = m.kind === 'artifact' && m.artifact_id ? artifacts.get(m.artifact_id) : undefined;
    if (!artifact || artifact.kind !== 'task' || artifact.status !== 'completed' || artifact.url || !artifact.preview || !m.task_id) return true;
    return !messages.some((a) => a.task_id === m.task_id && a.kind === 'text' && a.role === 'assistant' && !a.streaming
      && !(a.recipient_bot_ids ?? []).length && (a.sender_bot_id ?? a.bot_id) === (m.sender_bot_id ?? m.bot_id) && a.text.startsWith(artifact.preview));
  });
};

// A new name of a chat in this phone's state: an agent's goes to each of its chats, its row and its place in the menus.
const relabel = (s: State, chat: ChatState, to: string): void => {
  if (chat.id === chat.agentId) {
    for (const c of s.chats.values()) if (c.agentId === chat.id && c.id !== chat.id) Object.assign(c, { agentName: to, title: `${to} · ${c.label}` });
    for (const p of s.agents) if (p.id === chat.id) p.name = to;
    Object.assign(chat, { agentName: to, title: to, label: to });
  } else Object.assign(chat, { label: to, title: `${chat.agentName} · ${to}` });
  version += 1;
};

// "This turn stopped: <reason>" for the summary of a failed task: its first sentence in plain words. An error of the
// model's service that the Mac passes on as it came (an "API Error" with its JSON) reads as that.
const stoppedLine = (summary: string): string => {
  const said = summary.replace(/^Task failed:\s*/i, '').trim();
  const raw = said === '' || /^api error|[{}]/i.test(said);
  const first = raw ? 'The model’s service had an error.' : (said.match(/^.+?[.!?](?=\s|$)/)?.[0] ?? said).slice(0, 160);
  return `This turn stopped: ${/^[A-Z][a-z]/.test(first) ? first[0].toLowerCase() + first.slice(1) : first}`;
};

// A message of the Mac as a row of its chat (TranscriptMessageRow): a photo, a blocker, a file, a page of the Library, a
// background process that ended, an activity line or a bubble. `names` are the names of the Mac's agents.
const rowOfMessage = (m: LvMessage, at: number, artifacts: Map<string, LvArtifact>, names: Map<string, string>, handoff?: (m: LvMessage) => { id: string; title: string } | null): Msg => {
  // A hand-off of an agent to another one in its own chat: a link row to the chat that took the work.
  const passed = handoff?.(m);
  if (passed) return message(m.id, 'handoff', false, at, names.get((m.recipient_bot_ids ?? [])[0]) ?? '', { title: passed.title, detail: passed.id });
  const mine = m.role === 'user';
  // Who wrote a message to another agent, and to whom: the sender, an arrow and the others.
  const recipients = m.recipient_bot_ids ?? [];
  const to = recipients.length === 1 && recipients[0] === m.bot_id ? [] : recipients;
  const toNames = to.map((id) => names.get(id) ?? 'Deleted agent').join(', ');
  const from = m.sender_bot_id ?? '';
  const sender = from !== '' && names.has(from) && (from !== m.bot_id || recipients.length > 0)
    ? `${names.get(from)}${toNames === '' ? '' : ` → ${toNames}`}`
    : from !== '' && from !== m.bot_id ? 'Deleted agent' : mine && toNames !== '' ? `To ${toNames}` : '';
  // The message that this one answers: a blocker that the person answered in words, or a quoted message or page.
  let quote = '';
  let quoteAuthor = '';
  const blocker = m.decision_id ? blockerRows.get(m.decision_id) : undefined;
  if (mine && m.decision_id && m.reply_to?.message_id === m.decision_id) {
    quote = m.reply_to.text;
    quoteAuthor = m.reply_to.author;
  } else if (mine && blocker?.status === 'replied') {
    quote = blocker.title;
    quoteAuthor = names.get(blocker.bot_id) ?? 'Agent';
  } else if (m.reply_to) {
    quote = m.reply_to.text;
    quoteAuthor = m.reply_to.role === 'document' ? 'Library page' : m.reply_to.author;
  }
  const base = { sender, quote, quoteAuthor, from: `${m.role} ${[m.sender_bot_id ?? m.bot_id, ...recipients].join(' ')}`, reactions: m.reactions ?? [], streaming: m.streaming === true };
  // An image that the person attached shows as the image, and so does a reply of an agent that is one image.
  const artifact = m.artifact_id ? artifacts.get(m.artifact_id) : undefined;
  if (mine && m.kind === 'artifact' && m.artifact_id && IMAGE_NAME.test(m.text)) {
    return message(m.id, 'photos', true, at, '', { ...base, photos: [photoRef(`coconut-file://${m.artifact_id}`, '')] });
  }
  const photo = !mine && m.role === 'assistant' && m.kind === 'text' && !m.streaming && !m.decision_id && !m.artifact_id && !m.reply_to && !m.work_context
    ? photoIn(m.text) : null;
  if (photo) return message(m.id, 'photos', false, at, '', { ...base, photos: [photoRef(photo.address, photo.caption)] });
  if (m.kind === 'decision' && blocker) return message(m.id, 'blocker', false, at, '', { ...base, blocker: blockerOf(blocker, blockerRows), quiet: true });
  if (artifact) return message(m.id, 'artifact', mine, at, artifact.preview, { ...base, title: artifact.title });
  if (m.kind === 'document') return message(m.id, 'page', false, at, '', { ...base, title: m.text.trim() || 'Library page', detail: m.document_id ?? '' });
  const notice = m.role === 'assistant' ? m.process_notice : null;
  if (notice) {
    // ProcessNoticeRow: "Finished in coconut" or "Failed · exit 2", with the run time. A failure shows the last lines
    // of its output at once; the command shows on a tap.
    const status = (notice.ok ? 'Finished' : 'Failed') + (notice.place ? ` in ${notice.place}` : '');
    const caption = [status, !notice.ok && notice.exit_code != null ? `exit ${notice.exit_code}` : '', notice.duration ?? ''].filter((part) => part !== '').join(' · ');
    return message(m.id, 'process', false, at, caption, {
      ...base, title: notice.label || notice.command || 'Background task', detail: notice.ok ? said(notice.command) : said(notice.output) || said(notice.command),
      failed: !notice.ok,
    });
  }
  if (m.kind === 'activity') return message(m.id, 'activity', false, at, m.text, base);
  // The Mac's note of a turn that failed (an agent's `status` message; a Stop's is the system's) is a quiet line where it
  // happened, not words of the agent.
  if (m.kind === 'status' && m.role === 'assistant') return message(m.id, 'activity', false, at, stoppedLine(m.text), base);
  // The tap answer of a blocker is quiet; words that answer it are talk.
  return message(m.id, 'text', mine, at, m.text, {
    ...base, reads: mine && m.kind === 'text' && !m.decision_id, quiet: mine && !!m.decision_id && blocker?.status !== 'replied',
    fixed: m.kind !== 'text' || (m.role !== 'user' && m.role !== 'assistant'),
  });
};

const fromSnapshot = (snap: Snapshot): State => {
  const server = parse(snap.server_time);
  const rel = (iso: string): number => parse(iso) - server;
  // An archived chat shows too: Idle has it among the others, since the person merged Idle and Archived. A message of the person brings it back on the Mac.
  const bots = snap.bots;
  // A chat belongs to the agent that `chat_of` names; a chat of an older Mac without it, to the agent of its profile.
  const agentById = new Map(bots.filter((b) => !b.chat_of).map((b) => [b.id, b]));
  const agentOfProfile = new Map(bots.filter((b) => b.project === true && !b.archived).map((b) => [b.profile, b]));
  const artifacts = new Map(snap.artifacts.map((a) => [a.id, a]));
  blockerRows.clear();
  for (const d of snap.decisions) blockerRows.set(d.id, d);
  unsearched.clear();
  for (const m of snap.messages) if (m.kind !== 'text' || m.streaming) unsearched.add(m.id);
  // An answer that went, a dismissal and a failure end once the Mac no longer has the blocker pending.
  for (const [ref, holding] of answers) if (holding.sending && blockerRows.get(ref)?.status !== 'pending') answers.delete(ref);
  for (const ref of failures.keys()) if (blockerRows.get(ref)?.status !== 'pending') failures.delete(ref);
  const byBot = new Map<string, LvMessage[]>();
  for (const m of snap.messages) {
    const list = byBot.get(m.bot_id);
    if (list) list.push(m);
    else byBot.set(m.bot_id, [m]);
  }
  const bySent = (a: LvMessage, b: LvMessage): number =>
    (a.created_at < b.created_at ? -1 : a.created_at > b.created_at ? 1 : a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
  // A message of the main agent to another agent names the task of that agent: its chat and title.
  const taskById = new Map(snap.tasks.map((task) => [task.id, task]));
  const botById = new Map(bots.map((b) => [b.id, b]));
  const handoffOf = (m: LvMessage): { id: string; title: string } | null => {
    const to = (m.recipient_bot_ids ?? []).filter((id) => id !== m.bot_id);
    if (m.sender_bot_id !== m.bot_id || to.length === 0) return null;
    const task = m.task_id ? taskById.get(m.task_id) : undefined;
    const chatKey = task ? chatOf(task) : to[0];
    const target = botById.get(chatKey);
    return { id: chatKey, title: said(target?.chat_title) || said(task?.title) || target?.name || 'A chat' };
  };
  const chats = new Map<string, ChatState>();
  const agents: Agent[] = [];
  const waits: Wait[] = [];
  const names = new Map(bots.map((b) => [b.id, b.name]));
  const mainId = bots.find((b) => b.coconut === true)?.id ?? '';
  const queues = snap.tasks.filter((t) => (t.queued_messages ?? []).length > 0);
  // A held message that left its task's list while the task went on was taken by a turn; one that left it with a Stop
  // was not.
  const holding = new Set(queues.flatMap((t) => (t.queued_messages ?? []).map((q) => q.id)));
  const statusOf = new Map(snap.tasks.map((t) => [t.id, t.status]));
  for (const [id, holder] of everHeld) {
    const status = statusOf.get(holder) ?? '';
    if (!holding.has(id) && status !== '' && status !== 'cancelled' && status !== 'failed') taken.add(id);
  }
  for (const bot of bots) {
    const root = !bot.chat_of ? bot : agentById.get(bot.chat_of) ?? agentOfProfile.get(bot.profile) ?? bot;
    const agent = agentNameOf(root);
    if (!bot.chat_of && !bot.archived) agents.push({ id: bot.id, name: agent });
    // The messages that wait for the next turn stay in the chat as bubbles (Delivered), and the ones that the person
    // deleted go at once.
    const queue = heldOf(queues, bot.id);
    for (const h of queue) everHeld.set(h.id, h.task);
    const own = byBot.get(bot.id) ?? [];
    const messages = visible(own.sort(bySent), artifacts).map((m) => rowOfMessage(m, rel(m.created_at), artifacts, names, bot.coconut === true ? handoffOf : undefined));
    // What this phone sends to the chat and the Mac does not show yet.
    const sends = (outgoing.get(bot.id) ?? []).filter((send) => !shows(snap, bot.id, send) && !(send.went && ++send.states > 2));
    if (sends.length > 0) outgoing.set(bot.id, sends);
    else outgoing.delete(bot.id);
    for (const send of sends) for (const row of send.rows) messages.push({ ...row, at: row.at - server });
    // A chat that nobody wrote in shows nowhere (AgentChats.isBlank), but an agent's own and a starred chat always show. An
    // archived one shows only under Deleted chats of You.
    // A blocker and its tap answer count only in Inbox: they make no row and no unread of the chat.
    // The messages after the read mark (all of them for a chat never read; none known when the mark is older than them).
    const mark = messages.findIndex((m) => m.id === bot.last_read_message_id);
    const after = !bot.last_read_message_id ? messages : mark < 0 ? [] : messages.slice(mark + 1);
    const unread = Math.max(0, bot.unread_count - after.filter((m) => m.quiet && !m.mine).length);
    if (messages.every((m) => m.quiet) && queue.length === 0 && unread === 0 && bot.status === 'idle' && !bot.pinned && !!bot.chat_of) continue;
    // A further chat of an agent has a title of its own, which the list names after the agent (Bot.listName).
    // A chat that opened with files alone has the title `[attachment]` on the Mac: its files name it, as in the chat that the phone made.
    const lead: Array<{ name: string; type: string }> = [];
    for (const m of messages) {
      if (m.kind === 'photos') lead.push({ name: 'Photo.jpg', type: 'image/jpeg' });
      else if (m.kind === 'artifact') lead.push({ name: m.title, type: '' });
      else break;
    }
    const titled = said(bot.chat_title);
    const label = bot.chat_of ? (titled === '' || titled === ATTACHMENT_ONLY ? filesTitle(lead) : titled) || UNTITLED : agentNameOf(bot);
    chats.set(bot.id, {
      id: bot.id, kind: 'agent', agentId: root.id, agentName: agent, title: bot.chat_of ? `${agent} · ${label}` : label, label,
      messages, run: null, unread, readMark: bot.last_read_message_id ?? '',
      archived: bot.archived, muted: bot.notifications === false, queue, coconut: bot.coconut === true,
      renamable: bot.coconut !== true && (!!bot.chat_of || bot.project_key !== 'personal'),
    });
  }
  for (const task of snap.tasks) {
    const chat = chats.get(task.bot_id);
    if (!chat) continue;
    if (task.status === 'working') {
      // The newest step that the Mac reported: what the agent does now, and since when (AppStore.runningPhase).
      chat.run = {
        startedAt: rel(task.phase_started_at ?? task.created_at), turnAt: rel(task.turn_started_at ?? task.phase_started_at ?? task.created_at),
        phase: (task.phase && PHASES[task.phase]) || PHASES.working, detail: task.phase_detail ?? '',
      };
    }
  }
  const directs = liveSpaces.flatMap((t) => t.directs);
  for (const kept of archivedThreads.values()) if (!directs.some((d) => d.id === kept.id && d.messages.length > 0)) directs.push(kept);
  // The typing sign names the agent, not one chat: it shows in the chat of that agent with the newest
  // message, and stays there between the agent's short first message and the long one that follows.
  const newestOf = (d: LiveDirect): number => Math.max(-Infinity, ...d.messages.map((m) => parse(m.created_at)));
  const typingIn = new Map<string, LiveDirect>();
  for (const d of directs) {
    const was = typingIn.get(d.other);
    if (d.typing && (!was || newestOf(d) > newestOf(was))) typingIn.set(d.other, d);
  }
  for (const d of directs) {
    // A chat that its first message opened with files and no words has no title on the Mac: the files name it.
    // The title comes from the first message while the whole chat is loaded, and the last such title is kept for a newest
    // page that no longer holds the first message. The Mac names a chat by the ID of its first message.
    const opener = [...d.messages].sort((a, b) => a.first - b.first)[0];
    const whole = d.messages.length > 0 && (d.messages.length < SPACE_PAGE || opener.id === d.thread);
    const opened = !whole ? openedTitle.get(d.id) ?? '' : d.thread !== '' && d.thread !== 'main' ? filesTitle((opener?.files ?? []).map((f) => ({ name: f.name, type: f.type ?? '' }))) : '';
    if (whole) openedTitle.set(d.id, opened);
    const label = d.title || opened || d.name;
    outgoing.set(d.id, (outgoing.get(d.id) ?? []).filter((o) => !o.went || !d.messages.some((m) => m.id === o.id)));
    // A space agent of another Mac works while its typing sign shows (`typing`: the seconds left of the sign).
    const newest = [...d.messages].sort((a, b) => b.first - a.first)[0];
    const run = typingIn.get(d.other) === d ? { startedAt: newest ? rel(newest.created_at) : 0, phase: PHASES.working, detail: '' } : null;
    chats.set(d.id, named({
      id: d.id, kind: 'direct', agentId: '', agentName: d.name, title: label, label,
      run, unread: d.unread, readMark: '', queue: [], coconut: false,
      messages: [...[...d.messages].sort((a, b) => a.first - b.first).flatMap((m) => directRows(d, m, rel(m.created_at))),
        ...(outgoing.get(d.id) ?? []).flatMap((o) => o.rows.map((row) => ({ ...row, at: row.at - server })))],
      archived: archivedThreads.has(d.id), directAgent: d.other, thread: d.thread, blockerChat: d.blockerChat,
      answers: d.messages.flatMap((m) => (m.this_mac && m.reply_to ? [m.reply_to] : [])),
    }));
  }
  // A blocker waits in the chat that it names. A phone of a space without agents on the Mac has none of that Mac: the blocker of a space
  // agent names the direct chat with it (team_phone_cards.py), so the blockers come after the direct chats.
  for (const d of snap.decisions) {
    if (d.status === 'pending' && chats.has(d.bot_id)) {
      waits.push({ ref: d.id, chat: d.bot_id, at: rel(d.created_at), later: d.inbox_deferred_at ? parse(d.inbox_deferred_at) : 0 });
    }
  }
  const state: State = { zero: server, chats, agents, waits, spaceName: liveSpaces[0]?.name ?? '', counter: 0, mainId };
  for (const [key, shown] of showing) if (!shown.apply(state) || (shown.left -= 1) <= 0) showing.delete(key);
  return state;
};

// MARK: The pairing

// What this phone keeps of its pairing, in the Keychain (secret.keep): the Mac's route and key, the phone's key, the
// device token of the Mac's Coconut and the relay's client token.
interface Pairing {
  route: string;
  macKey: string;
  macName: string;
  deviceId: string;
  token: string;
  client: string;
  privateKey: string;
  publicKey: string;
}

let pairing: Pairing | null | undefined;
// What this run of the app last sent to PUT /v1/device/push (registerPhonePush).
let pushedAs = '';
const loadPairing = (store: Store): Pairing | null => {
  if (pairing === undefined) {
    try {
      const value = store.get(SAVED);
      pairing = value ? (JSON.parse(value) as Pairing) : null;
    } catch {
      pairing = null;
    }
  }
  return pairing;
};
// A phone that is no longer paired keeps nothing of the Mac: not its keys, its state, its cache or its models.
const forget = (store: Store, storage: Storage): void => {
  pairing = null;
  liveState = undefined;
  macNotify = undefined;
  macSchedule = null;
  lastPush = null;
  notifyRead = -1;
  [latest, keptSnap] = [null, null];
  cached = false;
  settingsGot = false;
  openedTitle.clear();
  archivedThreads.clear();
  outgoing.clear();
  unsent.clear();
  pageList = [];
  listedList = [];
  pageEdits.clear();
  showing.clear();
  toSend.clear();
  issueActs.clear();
  issueTicks.clear();
  issueKeys.clear();
  notifyPending.clear();
  schedulePending.clear();
  pageListOpens = -1;
  liveSpaces = [];
  spacesRead = false;
  directFiles.clear();
  directPaths.clear();
  kept.clear();
  unloadable.clear();
  macSpace = '';
  for (const folder of [FILES, PHOTOS]) void storage.fs.readdir(folder).then((names) => Promise.all(names.map((name) => storage.fs.rm(`${folder}/${name}`)))).catch(() => undefined);
  pairs += 1;
  try {
    store.forget(SAVED);
  } catch {
    // Nothing kept.
  }
  void withCache(storage, (db) => db.execute('DELETE FROM snapshot')).catch(() => undefined);
};

// The code that this phone shows, and the setup that the Mac sealed into its box.
let box: Box | null = null;
let setup: Setup | null = null;
let pairKeys: Keys | null = null;
// Pairings made since launch: the screens read the Keychain again after each.
let pairs = 0;

const boxRequest = (method: string, path = ''): Promise<Response> => fetch(`${RELAY}/v1/rendezvous/${box?.id ?? ''}${path}`, {
  method, headers: { Authorization: `Bearer ${box?.token ?? ''}` },
});

// MARK: The connection

// One socket of the relay, and the bytes it brought that no answer took yet.
interface Conn {
  key: string;
  socket: StreamSocket | null;
  open: boolean;
  ended: string;
  queue: Uint8Array[];
  waiters: Array<{ resolve: (bytes: Uint8Array) => void; reject: (error: Error) => void }>;
  n: number;
}

// The plan of a round: what its socket ticket authorizes, and the handshake that follows.
interface Plan {
  kind: 'pair' | 'token';
  route: string;
  macKey: Uint8Array;
  keys: Keys;
  psk: Uint8Array | null;
}

const tickets = new Map<string, { ticket: string; plan: Plan }>();
let conn: Conn | null = null;
let plan: Plan | null = null;
let tunnel: Tunnel | null = null;
let tunnelKey = '';
let version = 0;
// Each update of the Mac that says a page of the Library changed: the open page and a page tab read it again.
let pagesChanged = 0;
// Each read that the Mac answered, with or without a change: a page that waits for a fresh state counts them (`tapReads`).
let reads = 0;
let lastError = '';
// Whether the last error only says that a socket ended after its round read the Mac: no fault that the screens show.
let quiet = false;
// The Mac's state as it came, with every update since merged in: what the screens show, and where the next read of
// updates starts (its cursor). It outlives a round, so a new socket asks only for what changed meanwhile.
let latest: Snapshot | null = null;
// The state that the phone kept (`openKept`), until the Mac answers: the base of a rebuild before `latest` is set.
let keptSnap: Snapshot | null = null;
// The round that read the Mac once: its next reads wait on the Mac for a change.
let polled = '';
// The chat on the screen while the app is in front (`viewChat`), or none: each read of updates names it.
let viewing = '';

// The error of the last try, and whether it is quiet. A change moves the version, so the screens show the banner of the
// error, or drop it.
const settle = (error: string, lost = false): void => {
  if (error === lastError && lost === quiet) return;
  lastError = error;
  quiet = lost;
  version += 1;
};

// A turn of its own for the next step, so long work spreads over turns that each stay inside the budget.
const pause: Pause = () => {
  const scheduler = (globalThis as { scheduler?: { yield(): Promise<void> } }).scheduler;
  return scheduler ? scheduler.yield() : noPause();
};

const RELAY_ERRORS: Record<string, string> = {
  mac_offline: 'Your Mac does not answer. Check that it is awake.',
  host_reconnected: 'Your Mac connected again.',
  revoked: 'This phone is no longer paired with your Mac.',
  closed: 'Your Mac closed the connection.',
};
// Why a socket ended without a word of the relay: it had opened, or the relay refused it before it opened.
const LOST = 'The connection to your Mac ended.';
const REFUSED = 'Coconut could not connect to your Mac.';

const end = (c: Conn, reason: string): void => {
  if (c.ended !== '') return;
  c.ended = reason;
  for (const w of c.waiters.splice(0)) w.reject(new Error(reason));
};

const linkOf = (c: Conn): Link => ({
  send(bytes: Uint8Array): void {
    if (!c.socket || c.ended !== '') throw new Error(c.ended || 'The connection to your Mac is not open.');
    c.socket.send(bytes);
  },
  async next(patience: number): Promise<Uint8Array> {
    const queued = c.queue.shift();
    if (queued) return queued;
    if (c.ended !== '') throw new Error(c.ended);
    const bytes = await new Promise<Uint8Array>((resolve, reject) => {
      const timer = setTimeout(() => {
        c.waiters = c.waiters.filter((w) => w.reject !== fail);
        reject(new Error('Your Mac did not answer in time.'));
      }, patience);
      const fail = (error: Error): void => {
        clearTimeout(timer);
        reject(error);
      };
      c.waiters.push({ resolve: (b) => { clearTimeout(timer); resolve(b); }, reject: fail });
    });
    // The mapper woke this answer inside another answer's turn: go on in a turn of its own. An answer that was let go
    // meanwhile fails there, and the message stays for the next reader.
    try {
      await pause();
    } catch (error) {
      c.queue.unshift(bytes);
      throw error;
    }
    return bytes;
  },
  unread(bytes: Uint8Array): void {
    c.queue.unshift(bytes);
  },
  open: () => c.ended === '',
  pause,
});

const headers = (method: string, extra: Record<string, string> = {}): Record<string, string> => {
  const out: Record<string, string> = { Accept: 'application/json', ...extra };
  if (pairing) out.Authorization = `Bearer ${pairing.token}`;
  if (method !== 'GET') {
    out['Content-Type'] = 'application/json';
    out['Idempotency-Key'] ??= crypto.randomUUID();
  }
  return out;
};

const failureOf = (reply: Reply): string => {
  try {
    const body = JSON.parse(text(reply.body)) as { error?: string };
    if (body.error) return body.error;
  } catch {
    // Not JSON.
  }
  return `Your Mac could not do this (error ${reply.status}).`;
};
// The code of a refusal that the phone acts on.
const codeOf = (reply: Reply): string => {
  try {
    const code = (JSON.parse(text(reply.body)) as { code?: unknown }).code;
    return typeof code === 'string' ? code : '';
  } catch {
    return '';
  }
};

// Whether the session of the open socket takes requests. A new round (`prepare`) lets the socket of the last one go at
// once, so a write waits for the new one. `writing`: the writes that wait for their answer (`wakeRound`).
let roundKey = '';
let writing = 0;
const connected = (): boolean => tunnel !== null && !tunnel.session.broken && conn !== null && conn.ended === '' && tunnelKey === conn.key && conn.key === roundKey;
// How long a write waits for the connection, and how often it looks.
const CONNECT_WAIT = 25000;
const CONNECT_LOOK = 250;
// True once `ready` holds, false when it did not within that wait.
const until = async (ready: () => boolean): Promise<boolean> => {
  for (let waited = 0; !ready(); waited += CONNECT_LOOK) {
    if (waited >= CONNECT_WAIT) return false;
    await new Promise<void>((resolve) => setTimeout(resolve, CONNECT_LOOK));
  }
  return true;
};

// A write to the Mac on the open connection: a value as JSON, or the bytes of a JSON body made already. It returns the
// answer's JSON, or throws the Mac's reason. A write that comes while there is no connection (a round ended, and the
// next one connects) waits for the next one, and
// says why the Mac cannot be reached only when none comes.
const write = async (method: string, path: string, body: unknown, key?: string): Promise<unknown> => {
  if (!(await until(connected))) throw new Error(lastError || 'Your Mac is not connected.');
  const t = tunnel as Tunnel;
  const from = pairing;
  const bytes = body instanceof Uint8Array ? body : utf8(JSON.stringify(body ?? {}));
  // A read (GET) is safe to lose with its socket, so it does not hold a new round back.
  const counted = method === 'GET' ? 0 : 1;
  writing += counted;
  let reply: Reply;
  try {
    reply = await t.request(method, path, headers(method, key ? { 'Idempotency-Key': key } : {}), bytes);
  } finally {
    writing -= counted;
  }
  if (reply.status < 200 || reply.status >= 300) throw Object.assign(new Error(failureOf(reply)), { status: reply.status, code: codeOf(reply), from });
  return reply.body.length > 0 ? JSON.parse(text(reply.body)) : {};
};

// Whether a write failed with no reply of the Mac: the connection ended, was refused or never opened, or the Mac did not
// answer in time. A refusal of the Mac has a `status`. This is the one place that tells the two apart.
const cut = (error: unknown): boolean => error instanceof Error && !('status' in error);
// An answer of a blocker that a cut ended, and the one try that follows. Both tries carry the same `Idempotency-Key`, so a
// Mac that took the first answer returns its saved reply and answers nothing twice (service.py `mutate`; the same key
// of a space or phone blocker: team_asks.py, team_phone_cards.py). `write` waits for the connection by itself. The answer
// of the Mac comes back: a phone blocker names the conversation of the reply (`bot_id` and `thread`).
type Answered = { bot_id?: string; thread?: string };
const answerSent = async (body: Record<string, unknown>, ref: string, key: string = crypto.randomUUID()): Promise<Answered> => {
  try {
    return (await write('POST', `/v1/decisions/${ref}/answer`, body, key)) as Answered;
  } catch (error) {
    if (!cut(error)) throw error;
    return (await write('POST', `/v1/decisions/${ref}/answer`, body, key)) as Answered;
  }
};

// MARK: The queue of the demo

// A queued message of a chat, as the screens read it now.
const queuedIn = (chatId: string, id: string): { chat: ChatState | undefined; held: Held | undefined } => {
  const chat = ensure().chats.get(chatId);
  return { chat, held: chat?.queue.find((h) => h.id === id) };
};
// A message that the person can edit or delete: one that no turn has yet.
const changes = (h: Held): boolean => h.state === 'queued' && h.task !== '';
// MARK: Attachments

// The largest file that the Mac takes (`_attachment` in backend/coconut/service.py, FileRules.largest), and the longest
// side of a photo that goes as it is (FileFit.longestSide).
const LARGEST = 4 * 1024 * 1024;
const LONGEST_SIDE = 2400;
const SIZE_TEXT = 'Choose a file between 1 byte and 4 MB.';
const CANNOT_SEND = 'This file cannot be sent.';
// `_validate_attachments`: a message takes at most 20 files.
const MOST_FILES = 20;
// A message of a chat with a space agent takes at most 4 files (MAX_FILES in backend/coconut/team_store.py).
const SPACE_FILES = 4;
// The most files that one message of a chat takes: a chat with a space agent takes them only when its Mac says so
// (`direct_files`), at most SPACE_FILES.
const fileLimit = (chatId: string, kind: string, live: boolean): number =>
  kind !== 'direct' || !live ? MOST_FILES : directOf(chatId)?.files === true ? SPACE_FILES : 0;
// What one answer may send on a socket in all its turns: 1 MiB (Exact, LLP 1016.000 D7, `socket answer exceeds 1 MiB`).
// A message and its files go in one answer (`sendMessage`), so they share it: the files of a message can take about
// 750 KB, as base64 in frames of the tunnel, and a photo becomes a JPEG that fits what is left. Sending files in parts
// over more answers would lift this.
const ANSWER_BYTES = 1024 * 1024;
// What a request costs besides its body: the head with its headers, the end, and space to spare; and what the answer
// keeps aside besides.
const REQUEST_BYTES = 2048;
const SPARE_BYTES = 16 * 1024;
// What a body of `size` bytes costs in frames of the tunnel (a header of 6 bytes and a tag of 16 for each).
const bodyBytes = (size: number): number => size + Math.ceil(size / MAX_PAYLOAD) * 22;
// What the file of `size` bytes named `name` costs as an upload, and the largest file that `left` takes.
const uploadBytes = (name: string, size: number): number => REQUEST_BYTES + bodyBytes(utf8(name).length * 2 + 128 + Math.ceil(size / 3) * 4);
const bytesFor = (name: string, left: number): number => Math.floor(((left - uploadBytes(name, 0)) * 3) / 4 * (MAX_PAYLOAD / (MAX_PAYLOAD + 22)));
const TOO_MUCH = 'The files of one message can take about 750 KB in this app.';

// A file of the pickers, as `change` gives it (`Picked`): `width` and `height` are null when the picker did not read them.
interface PickedFile { path: string; name: string; type: string; size: number; width: number | null; height: number | null; duration: number | null }

// FileFit.jpegName: a photo that becomes a JPEG takes the extension .jpg.
const jpegName = (name: string): string => `${name.replace(/\.[^./]*$/, '') || 'Photo'}.jpg`;

// The file as it goes to the Mac (FileFit.outcome of an agent chat, which keeps the metadata of a photo), within the
// `left` that the message leaves it: a file of the file picker as it is, from 1 byte to 4 MB. A photo of the library goes
// as it is when it fits 2400 pixels and the space and is no HEIC or HEIF image, and a GIF always does, because a JPEG
// loses its frames; any other photo becomes a JPEG of at most 2400 pixels that fits the space.
const fitted = async (storage: Storage, file: PickedFile, photo: boolean, n: number, left: number): Promise<{ path: string; name: string; size: number }> => {
  const type = file.type.toLowerCase();
  const heif = /^image\/hei[cf]/.test(type) || /\.hei[cf]$/i.test(file.name);
  // Unknown sizes (a pasted picture) must be fitted.
  const longest = file.width === null || file.height === null ? Infinity : Math.max(file.width, file.height);
  const fits = Math.min(LARGEST, bytesFor(file.name, left));
  const keep = !photo || !type.startsWith('image/') || type === 'image/gif' || (!heif && longest <= LONGEST_SIDE && file.size <= fits);
  if (keep) {
    if (file.size < 1 || file.size > LARGEST) throw new Error(SIZE_TEXT);
    if (file.size > fits) throw new Error(TOO_MUCH);
    return { path: file.path, name: file.name, size: file.size };
  }
  const name = jpegName(file.name);
  const most = Math.min(LARGEST, bytesFor(name, left));
  if (most < 16 * 1024) throw new Error(TOO_MUCH);
  try {
    await storage.fs.mkdir(UPLOADS);
  } catch (error) {
    if ((error as { code?: string }).code !== 'EEXIST') throw error;
  }
  try {
    const out = await storage.fs.compressImage(file.path, `${UPLOADS}/${crypto.randomUUID()}-${n}.jpg`, { maxDimension: LONGEST_SIDE, maxBytes: most, quality: 0.8 });
    return { path: out.path, name, size: out.size };
  } catch (error) {
    const code = (error as { code?: string }).code;
    throw new Error(code === 'unfit' || code === 'too-large' ? (most < LARGEST ? TOO_MUCH : SIZE_TEXT) : CANNOT_SEND);
  }
};

const BASE64 = Uint8Array.from('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/', (c) => c.charCodeAt(0));
// What POST /v1/team/rooms/<space>/files takes: `fields`, then the bytes in base64 under `key`. The base64 goes straight into the bytes of the body, a part of
// the file in each turn, so a file of 4 MB makes no string of 5.6 MB.
const attachmentBody = async (fields: Record<string, unknown>, key: string, bytes: Uint8Array): Promise<Uint8Array> => {
  const head = utf8(`${JSON.stringify(fields).slice(0, -1)},"${key}":"`);
  const tail = utf8('"}');
  const out = new Uint8Array(head.length + Math.ceil(bytes.length / 3) * 4 + tail.length);
  out.set(head, 0);
  let o = head.length;
  const STEP = 3 * 32768;
  for (let start = 0; start < bytes.length; start += STEP) {
    const end = Math.min(start + STEP, bytes.length);
    let i = start;
    for (; i + 2 < end; i += 3) {
      const n = (bytes[i] << 16) | (bytes[i + 1] << 8) | bytes[i + 2];
      out[o++] = BASE64[n >>> 18];
      out[o++] = BASE64[(n >>> 12) & 63];
      out[o++] = BASE64[(n >>> 6) & 63];
      out[o++] = BASE64[n & 63];
    }
    // The last one or two bytes of the file, with the padding of base64.
    if (i < end) {
      const two = end - i === 2;
      const n = (bytes[i] << 16) | (two ? bytes[i + 1] << 8 : 0);
      out[o++] = BASE64[n >>> 18];
      out[o++] = BASE64[(n >>> 12) & 63];
      out[o++] = two ? BASE64[(n >>> 6) & 63] : 61;
      out[o++] = 61;
    }
    await pause();
  }
  out.set(tail, o);
  return out;
};

// The rows of the files of a message: the pictures as one row of photos, each other file as a row with its name.
const fileRows = (id: string, at: number, files: PickedFile[]): Msg[] => {
  const pictures = files.filter((f) => f.type.toLowerCase().startsWith('image/') || IMAGE_NAME.test(f.name));
  return [...(pictures.length === 0 ? [] : [message(`${id}-p`, 'photos', true, at, '', {
    photos: pictures.map((f) => ({ key: `url:${f.path}`, file: '', url: f.path, caption: '', width: f.width ?? 0, height: f.height ?? 0 })), from: 'user',
  })]), ...files.filter((f) => !pictures.includes(f)).map((f, i) => message(`${id}-${i}`, 'artifact', true, at, bytesText(f.size), { title: f.name }))];
};

// The files of a message on the Mac, one upload each, in the order of the picks (AppStore.uploadAttachment): the ids
// that `post` gives back, which the message names. Each file is fitted into what the message and the files before it
// leave of the answer's bytes before any goes, so a message whose files do not fit sends none. A copy that a photo
// needed goes away after the uploads.
type Post = (fit: { path: string; name: string; size: number }, bytes: Uint8Array, file: PickedFile) => Promise<string>;
// `ids` keeps the files that the Mac took, so a retry of the same send does not fit or upload them again, and they take
// none of the bytes of its answer.
const upload = async (storage: Storage, words: string, files: PickedFile[], photos: string[], post: Post, ids: string[] = []): Promise<string[]> => {
  const fits: Array<{ path: string; name: string; size: number }> = [];
  try {
    let left = ANSWER_BYTES - SPARE_BYTES - REQUEST_BYTES - bodyBytes(utf8(words).length * 2 + 512);
    for (const [n, file] of files.entries()) {
      if (n < ids.length) continue;
      const fit = await fitted(storage, file, photos.includes(file.path), n, left);
      fits[n] = fit;
      left -= uploadBytes(fit.name, fit.size);
      if (left < 0) throw new Error(TOO_MUCH);
    }
    for (const [n, fit] of fits.entries()) {
      if (!fit) continue;
      const bytes = new Uint8Array(await storage.fs.readFile(fit.path));
      if (bytes.length < 1 || bytes.length > LARGEST) throw new Error(SIZE_TEXT);
      const id = await post(fit, bytes, files[n]);
      if (!id) throw new Error('Your Mac did not keep the file.');
      ids.push(id);
    }
    return ids;
  } finally {
    for (const [n, fit] of fits.entries()) {
      if (fit && fit.path !== files[n].path) await storage.fs.rm(fit.path).catch(() => undefined);
    }
  }
};

// The size of a file as the Mac writes it under the file (`preview` of an attachment).
const bytesText = (size: number): string => `${String(size).replace(/\B(?=(\d{3})+(?!\d))/g, ',')} bytes`;

// One upload of a file to a space of a Mac (the draft that a message with `files` names).
const spaceFile = (spaceBase: string): Post => async (fit, bytes, file) => {
  const type = fit.path !== file.path ? 'image/jpeg' : file.type;
  const made = (await write('POST', `${spaceBase}/files`, await attachmentBody({ name: fit.name, ...(type ? { type } : {}) }, 'content', bytes))) as { file?: { id?: string } };
  return made.file?.id ?? '';
};

const gunzip = async (bytes: Uint8Array): Promise<Uint8Array> => {
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(bytes);
      controller.close();
    },
  }).pipeThrough(new DecompressionStream('gzip') as unknown as ReadableWritablePair<Uint8Array, Uint8Array>);
  const reader = stream.getReader();
  const parts: Uint8Array[] = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    parts.push(value);
    size += value.length;
  }
  const out = new Uint8Array(size);
  let at = 0;
  for (const part of parts) {
    out.set(part, at);
    at += part.length;
  }
  return out;
};

// The JSON of an answer, which the Mac gzips when the request takes it.
const jsonOf = async (reply: Reply): Promise<unknown> => {
  const encoding = Object.entries(reply.headers).find(([name]) => name.toLowerCase() === 'content-encoding')?.[1] ?? '';
  const body = encoding.toLowerCase() === 'gzip' ? await gunzip(reply.body) : reply.body;
  await pause();
  const value = JSON.parse(text(body)) as unknown;
  await pause();
  return value;
};

// The notification settings of the Mac (GET /v1/state/settings). A read that fails keeps what the app had, and a later
// one tries again.
const readSettings = async (t: Tunnel, at: number): Promise<void> => {
  settingsAt = at;
  try {
    const reply = await t.request('GET', '/v1/state/settings', headers('GET', { 'Accept-Encoding': 'gzip' }));
    if (reply.status !== 200) return;
    const settings = (await jsonOf(reply)) as { notifications?: NotifySettings | null };
    settingsGot = true;
    macNotify = settings.notifications ?? null;
    version += 1;
  } catch {
    // Kept as it was.
  }
};

// MARK: The cache

// The last state of the Mac on the phone (SQLite), so a launch shows the chats
// before the Mac answers, or without it: one row, for the Mac of the pairing. It is only shown: the first read of a
// launch still takes the whole state, so a state that the phone kept for days never grows with their updates.
const CACHE_EVERY = 10_000;
// The time on the Mac of the last write, whether the state changed since, whether the screens show the cache because
// the Mac has not answered yet, and the reads of it that this launch tried.
let cachedAt = -Infinity;
let unsaved = false;
let cached = false;
let cacheTries = 0;
// An open database locks its file, so one use of the cache at a time, in order.
let cacheTail: Promise<void> = Promise.resolve();
const withCache = async <T>(storage: Storage, work: (db: Database) => Promise<T>): Promise<T> => {
  const previous = cacheTail;
  let release = (): void => undefined;
  cacheTail = new Promise<void>((resolve) => {
    release = resolve;
  });
  try {
    await previous;
    const db = await storage.sqlite.open(CACHE);
    try {
      const table = await db.query("SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = 'snapshot'");
      if (table.rows.length === 0) await db.execute('CREATE TABLE IF NOT EXISTS snapshot (route TEXT PRIMARY KEY, state TEXT NOT NULL)');
      return await work(db);
    } finally {
      await db.close();
    }
  } finally {
    release();
  }
};

// The kept state of the Mac of `route`, or null: none, another Mac's, or one that cannot be read. It throws when the
// storage does not answer.
const readCache = async (storage: Storage, route: string): Promise<Snapshot | null> => {
  const found = await withCache(storage, (db) => db.query('SELECT state FROM snapshot WHERE route = ?', [route]));
  const value = found.rows[0]?.[0];
  if (typeof value !== 'string') return null;
  await pause();
  try {
    return JSON.parse(value) as Snapshot;
  } catch {
    return null;
  } finally {
    await pause();
  }
};

// The state replaces the kept one, and a state of another Mac goes. A write that fails leaves the last one.
const saveCache = async (storage: Storage, route: string, snap: Snapshot): Promise<void> => {
  try {
    await pause();
    // Of the chats with space agents, the 30 with the newest messages keep their messages, so the string stays small.
    const newest = (d: LiveDirect): number => Math.max(0, ...d.messages.map((m) => parse(m.created_at)));
    const kept = new Set((snap.spaces ?? []).flatMap((t) => t.directs).sort((a, b) => newest(b) - newest(a)).slice(0, 30));
    snap = { ...snap, spaces: snap.spaces?.map((t) => ({ ...t, directs: t.directs.map((d) => (kept.has(d) ? d : { ...d, messages: [] })) })) };
    // SQLite takes at most 16 MiB in one value, and a character of JSON is at most 3 bytes: a state over the bound keeps
    // no chats of space agents.
    const whole = JSON.stringify(snap);
    const value = whole.length > 5_000_000 && snap.spaces ? JSON.stringify({ ...snap, spaces: [] }) : whole;
    await pause();
    await withCache(storage, (db) => db.transaction([
      { sql: 'DELETE FROM snapshot WHERE route != ?', params: [route] },
      { sql: 'INSERT INTO snapshot (route, state) VALUES (?, ?) ON CONFLICT(route) DO UPDATE SET state = excluded.state', params: [route, value] },
    ]));
  } catch {
    // Kept as it was.
  }
};

// A launch shows the last state that the phone kept until the Mac answers, also without the Mac. The first screen waits
// for it (`loadSaved`); `sync` tries again, three reads in all.
const openKept = async (store: Store, storage: Storage): Promise<void> => {
  const paired = loadPairing(store);
  if (liveState || latest || cacheTries >= 3 || !paired) return;
  cacheTries += 1;
  try {
    const snap = await readCache(storage, paired.route);
    cacheTries = 3;
    // A `forget` during the read made the snapshot one of another pairing: it shows nothing.
    if (snap && pairing === paired && !liveState && !latest) {
      for (const [id, title] of Object.entries(snap.titles ?? {})) if (!openedTitle.has(id)) openedTitle.set(id, title);
      takeSpaceName(snap);
      // The chats with space agents as the phone kept them, with no typing sign of the past. A cache of an older build has none.
      // One Mac serves several members: only the pairing that saved them (`device`) gets them.
      liveSpaces = (snap.device === paired.deviceId ? snap.spaces ?? [] : []).map((t) => ({ ...t, directs: t.directs.map((d) => ({ ...d, typing: false })) }));
      liveState = fromSnapshot(snap);
      keptSnap = snap;
      cached = true;
      version += 1;
    }
  } catch {
    // The app's storage did not answer: the next read tries again, three times in all.
  }
};

// The answer of `sync` for the round of `key`. A round whose session read the Mac and then ended gives way to the next
// one soon (`quick`), so a connection that drops comes back within seconds; a round that never reached the Mac waits
// the longer time of `retrying`.
const status = (key = ''): Live => ({ version, pairs, error: lastError, quick: key !== '' && polled === key, pages: pagesChanged, reads });

const none: Agent = { id: '', name: '' };
const idle: Turn = { running: false, startedAt: 0, stepAt: 0, phase: '', writing: false, detail: '', model: '' };
const emptyChat: Chat = {
  id: '', kind: 'agent', title: '', agent: '', messages: [], turn: idle, toolbar: false, live: false, missing: 0, muted: false, canDelete: false, canRename: false, waiting: '',
  heard: '', heardAt: 0, readTo: 0, files: 0,
};
const rowDefaults: Message = {
  id: '', kind: 'text', mine: false, author: '', at: 0, title: '', body: '', detail: '', failed: false, startsDay: false, stamped: false, follows: false, tail: true, newLine: false, sender: '',
  quote: '', quoteAuthor: '', photos: [], blocker: [], receipt: '', held: false, reactions: [], chosen: [], react: false, paras: [], bubbles: [],
};

// MARK: Markdown in a bubble

// A bubble lays out its Markdown as Messages and Notes do on a phone: a list item's bullet hangs at the edge of its level
// and its words start 18 points in, each level 18 points further, with no margin before the first level; blocks sit 7
// points apart and the items of one list 3. The reader of Exact indents a list 40 points a level (the browser's
// padding of a list), which left a nested list a column under half the width of the screen. Each block is still
// Markdown, so bold, links and code inside it read as before; a code block, a quote and a table stay whole.
type Para = Message['paras'][number];
type Group = Message['bubbles'][number];
const LIST_ITEM = /^( *)([-*+]|\d{1,3}[.)])\s+(.*)$/;
const FENCE = /^\s*(```|~~~)/;
const BULLETS = ['•', '◦', '–'];
const parasKept = new Map<string, Para[]>();
// The runs of a paragraph whose only Markdown is `**bold**`, for the 500 weight (shape Run); none for any other mark.
const OTHER_MARK = /[*_`[\]~<>\\]|^\s*#/;
const strongRuns = (text: string): Para['runs'] => {
  const parts = text.split('**');
  if (parts.length < 3 || parts.length % 2 === 0 || parts.some((x) => OTHER_MARK.test(x))) return [];
  return parts.flatMap((x, i) => (x === '' ? [] : [{ key: `${i}`, text: x, strong: i % 2 === 1 }]));
};
// The bubbles of an agent's reply (Grok Bot): paragraphs that follow each other stay together; a list takes the line
// before it when that line ends with ":"; a code block stands alone; the last paragraph of a group, when it is one short
// sentence, stands alone; more than six bubbles go into the sixth.
const MOST_BUBBLES = 6;
const bubblesOf = (paras: Para[]): Group[] => {
  const groups: { kind: string; paras: Para[] }[] = [];
  for (const p of paras) {
    const kind = p.kind === 'item' ? 'list' : p.kind === 'code' || p.kind === 'table' ? 'code' : 'text';
    const last = groups[groups.length - 1];
    const lead = last?.kind === 'text' ? last.paras[last.paras.length - 1] : undefined;
    if (last && last.kind === kind && kind !== 'code') last.paras.push(p);
    else if (kind === 'list' && last && lead && lead.text.trim().endsWith(':') && !lead.text.includes('\n')) {
      last.paras.pop();
      if (last.paras.length === 0) groups.pop();
      groups.push({ kind, paras: [lead, p] });
    } else groups.push({ kind, paras: [p] });
  }
  const end = groups[groups.length - 1];
  const closing = end?.kind === 'text' && end.paras.length > 1 ? end.paras[end.paras.length - 1] : undefined;
  if (end && closing && closing.text.length <= 120 && !closing.text.includes('\n')) {
    end.paras.pop();
    groups.push({ kind: 'text', paras: [closing] });
  }
  const kept = groups.slice(0, MOST_BUBBLES - 1);
  const rest = groups.slice(MOST_BUBBLES - 1).flatMap((g) => g.paras);
  if (rest.length > 0) kept.push({ kind: 'text', paras: rest });
  return kept.map((g, i) => ({ key: `${i}`, paras: g.paras.map((p, j) => (j === 0 ? { ...p, space: 0 } : p)) }));
};
const parasOf = (body: string): Para[] => {
  const known = parasKept.get(body);
  if (known) return known;
  const out: Para[] = [];
  let lines: string[] = [];
  let code: string[] | null = null;
  let levels: number[] = [];
  let blank = false;
  const add = (kind: string, level: number, mark: string, text: string, rows: Para['rows'] = []): void => {
    const last = out[out.length - 1];
    const space = !last ? 0 : kind === 'item' && last.kind === 'item' && !blank ? 3 : kind === 'code' || kind === 'table' || last.kind === 'code' || last.kind === 'table' ? 12 : 7;
    out.push({ key: `${out.length}`, kind, level, mark, text, space, runs: kind === 'code' || kind === 'table' ? [] : strongRuns(text), rows });
    blank = false;
  };
  // A paragraph whose lines all start with "|" and whose second line is a rule of dashes is a table (GitHub's form).
  const cellsOf = (line: string): string[] => line.trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim());
  const flush = (): void => {
    if (lines.length > 1 && lines.every((l) => l.trim().startsWith('|')) && /^[\s|:-]+$/.test(lines[1])) {
      const lined = [lines[0], ...lines.slice(2)].map(cellsOf);
      const asked = lined[0].map((_, j) => Math.min(200, Math.max(72, 8 * Math.max(...lined.map((cs) => cs[j]?.length ?? 0)) + 24)));
      const spare = Math.max(0, 330 - asked.reduce((a, b) => a + b, 0)) / asked.length;
      const widths = asked.map((w) => w + spare);
      const span = widths.reduce((a, b) => a + b, 0);
      add('table', 0, '', lines.join('\n'), lined.map((cs, i) => ({ key: `${i}`, span, cells: cs.map((c, j) => ({ key: `${j}`, text: c, strong: i === 0, w: widths[j] ?? 72 })) })));
    } else if (lines.length > 0) add('text', 0, '', lines.join('\n'));
    lines = [];
  };
  for (const line of body.replace(/\r\n?/g, '\n').split('\n')) {
    if (code) {
      code.push(line);
      if (FENCE.test(line)) {
        add('code', 0, '', code.slice(1, -1).join('\n'));
        code = null;
      }
      continue;
    }
    if (FENCE.test(line)) {
      flush();
      code = [line];
      continue;
    }
    if (line.trim() === '') {
      flush();
      blank = out.length > 0;
      continue;
    }
    const item = LIST_ITEM.exec(line);
    const last = out[out.length - 1];
    if (item) {
      flush();
      const indent = item[1].length;
      while (levels.length > 0 && levels[levels.length - 1] > indent) levels.pop();
      if (levels.length === 0 || levels[levels.length - 1] < indent) levels.push(indent);
      const level = levels.length - 1;
      const mark = /\d/.test(item[2]) ? `${parseInt(item[2], 10)}.` : BULLETS[Math.min(level, BULLETS.length - 1)];
      // A word that would start a list or a heading again stays a word.
      add('item', level, mark, item[3].replace(/^(\d{1,3}[.)]|[-*+#>])(\s)/, '\\$1$2'));
    } else if (last && last.kind === 'item' && lines.length === 0 && (!blank || /^ {2,}/.test(line))) {
      // The next line of an item, or a lazy one under it.
      last.text = `${last.text} ${line.trim()}`;
      last.runs = strongRuns(last.text);
      blank = false;
    } else {
      // The lines after a blank line make one paragraph (a flush here split off its first line, so a table lost its
      // header row).
      blank = false;
      levels = [];
      if (/^#{1,6}\s/.test(line)) {
        flush();
        add('text', 0, '', line);
      } else {
        lines.push(line);
      }
    }
  }
  if (code) add('code', 0, '', code.slice(1).join('\n'));
  flush();
  if (parasKept.size > 500) parasKept.clear();
  parasKept.set(body, out);
  return out;
};

// The reactions of a message (MessageReactions): the person's own, on a saved message of a
// chat with an agent, Thumbs up and Thumbs down. A change shows at once and stays until the Mac's state has it.
const REACTIONS = ['👍', '👎', '❤️', '😄', '🎉', '👀'];

// The one reaction of the person on a message of a chat with a space agent (docs/team-log.md, "Reactions"): a new
// emoji replaces it, and the same emoji again takes it back (PUT <chat>/messages/<entry>/reaction, as
// AppStore.reactToTeamMessage). A tap on the reaction of another person under the bubble changes nothing.
const SPACE_REACTIONS = ['👍', '❤️', '😂', '😮', '😢', '🙏'];
// The reaction shows at once (the demo keeps it so), and the Mac's answer replaces it; a refusal puts the old one back.
const reactInDirect = (chat: ChatState, m: Msg, emoji: string, on: boolean): Change => {
  const before = m.chosen?.[0] ?? '';
  const after = on ? emoji : before === emoji ? '' : before;
  if (!SPACE_REACTIONS.includes(emoji) || after === before) return done;
  const direct = useLive ? directOf(chat.id) : undefined;
  const entry = encodeURIComponent(m.entry ?? '');
  if (useLive && (!direct || entry === '')) return refused('');
  const key = showNow((st) => {
    const x = st.chats.get(chat.id)?.messages.find((y) => y.id === m.id);
    const had = x?.chosen?.[0] ?? '';
    if (!x || had === after) return false;
    const all = [...x.reactions.filter((e) => e !== had), after];
    Object.assign(x, { reactions: SPACE_REACTIONS.filter((e) => all.includes(e)), chosen: after === '' ? [] : [after] });
    return true;
  });
  if (!direct) return done;
  const base = `/v1/team/rooms/${encodeURIComponent(direct.space)}/directs/${encodeURIComponent(direct.other)}`;
  return later('chat', async () => {
    try {
      const answer = (await write('PUT', `${base}/messages/${entry}/reaction`, { emoji: after })) as { message?: { reactions?: LvReaction[] | null } };
      // The Mac's copy of the message takes the reactions that the Mac answered.
      // The held copy now differs from the one that its `changed` names, so the next read gets its page.
      const held = directOf(chat.id);
      const source = held?.messages.find((x) => x.id === m.entry);
      if (source) source.reactions = answer.message?.reactions ?? [];
      if (held) held.changed = undefined;
      took(key);
      rebuild();
      return '';
    } catch (error) {
      putBack(key);
      return `The reaction was not confirmed. ${failed(error)}`;
    }
  });
};

const failed = (error: unknown): string => (error instanceof Error ? error.message : String(error));

// The model and the effort of every chat of the demo. `pick` makes the choice from the selection on the screen.
const choose = (catalog: Catalog, pick: (s: Selection) => Selection): Change => {
  const selection = pick(catalog.default);
  catalog.default = { ...selection, reasoning_effort: selection.reasoning_effort ?? entryOf(catalog, selection)?.default_reasoning_effort ?? null };
  return done;
};

// MARK: The chat's blockers and photos

// The read mark that each chat opened with (UnreadMark): the view counts its openings, and the first source that a new
// opening asks (the chat or its read) takes the mark before the read clears the count.
const newLines = new Map<string, string>();
const opening = new Map<string, number>();
const markOf = (chat: ChatState, opened: number): void => {
  if (opening.get(chat.id) === opened) return;
  opening.set(chat.id, opened);
  newLines.set(chat.id, chat.unread > 0 ? chat.readMark : '');
};

// Whether words may choose an option, or only a tap on the blocker. It mirrors the follow-up rule of the Mac
// (decision_inbox.py, answer of a reply): a native approval takes only "no" from words; an approval of a blocker with
// pictures, of a draft, or of a decision that is not a question needs the tap; and so does a task for the person's agent.
const typedOk = (c: BlockerData, o: Opt): boolean => !(
  (o.task ?? '') !== ''
  || (c.kind === 'native_approval' && o.answer !== 'reject')
  || (o.answer === 'approve' && (c.previews.length > 0 || c.draft !== null || (c.kind ?? 'question') !== 'question')));
// The words of a blocker as its page shows them. The line that names who asks ("<agent> asks you in <team>.", which
// askerOf reads) does not show. A line "- <option>: <what it does>" of an option without an explanation becomes that
// option's explanation and leaves the words. A line of one Markdown link, with at most the size of a change after it
// ("+12 −3"), is a reference row that opens it (refOf); a paragraph of one Markdown image is a photo; such rows or
// photos in sequence are one list or one row of photos. A link inside a sentence and other words stay Markdown.
const ASKED_LINE = /^.+? asks you in [^\n]+\.$/;
const OPTION_LINE = /^[-*]\s+(?:\*\*)?(.+?)(?:\*\*)?:\s+(.+)$/;
const LINK_LINE = /^\[((?:\\.|[^\]\\])+)\]\(<?([^\s<>]+?)>?\)\s*(.*)$/;
const DIFF = /\+\s?([\d,]+)\s+[−-]\s?([\d,]+)/;
// A reference row by what any address says, for every host: the title is the link's words without a leading name of
// the number ("PR 9375: "); the line under it is the first two parts of the path as "owner/repo" when the path has
// three parts or more, else the host, then the last number of the path as "#9375"; the size of the change comes from
// the words or the rest of the line.
// A link to a page of the app (`coconut://page/<key>`, as appLink reads it) is a row of that page: the Library's title
// of the page, else the link's words.
const PAGE_LINK = /^coconut:\/\/page\/([a-z0-9][a-z0-9-]{0,63})\/?$/i;
const refOf = (line: string): Blocker['body'][number]['links'][number] | null => {
  const m = LINK_LINE.exec(line);
  const key = m && m[3] === '' ? PAGE_LINK.exec(m[2])?.[1].toLowerCase() : undefined;
  if (m && key) {
    const page = (useLive ? pageList : demoPages).find((d) => d.key === key) ?? keyedPages.get(key);
    return {
      key: '', url: m[2], title: page?.title ?? m[1].replace(/\\(.)/g, '$1'), detail: 'Page', plus: '', minus: '',
      page: page?.id ?? '', at: page ? parse(page.updated_at) : 0, why: page ? '' : 'Cannot open: not shared with you, or deleted', chat: '', count: 0,
    };
  }
  const host = m ? hostOf(m[2]) : '';
  if (!m || host === '' || (m[3] !== '' && !new RegExp(`^[(,·]?\\s*${DIFF.source}\\s*\\)?\\.?$`).test(m[3]))) return null;
  const words = m[1].replace(/\\(.)/g, '$1');
  const parts = m[2].replace(/^[a-z]+:\/\/[^/]+/i, '').split(/[?#]/)[0].split('/').filter((x) => x !== '');
  const number = [...parts].reverse().find((x) => /^\d+$/.test(x)) ?? '';
  const named = new RegExp(`^[A-Za-z]{0,12}\\s*#?${number}\\s*[:—–-]\\s+(.+)$`).exec(words);
  const diff = DIFF.exec(m[3]) ?? DIFF.exec(words);
  return {
    key: '', url: m[2], title: number !== '' && named ? named[1] : words,
    detail: [parts.length >= 3 ? `${parts[0]}/${parts[1]}` : host, number !== '' ? `#${number}` : ''].filter((x) => x !== '').join(' '),
    plus: diff ? diff[1] : '', minus: diff ? diff[2] : '', page: '', at: 0, why: '', chat: '', count: 0,
  };
};
const blockerBody = (c: BlockerData): { blocks: Blocker['body']; explained: Map<string, string> } => {
  const open = new Map(c.options.filter((o) => o.explanation === '').map((o) => [o.label.trim().toLowerCase(), o.id]));
  const explained = new Map<string, string>();
  const blocks: Blocker['body'] = [];
  c.context.forEach((paragraph, i) => {
    if (i === 0 && ASKED_LINE.test(paragraph)) return;
    const text = paragraph.split('\n').filter((line) => {
      const m = OPTION_LINE.exec(line.trim());
      const id = m ? open.get(m[1].trim().toLowerCase()) : undefined;
      if (!m || id === undefined || explained.has(id)) return true;
      explained.set(id, m[2].trim());
      return false;
    }).join('\n').trim();
    if (text === '') return;
    const push = (kind: string, words: string): Blocker['body'][number] => {
      const last = blocks[blocks.length - 1];
      const block = last && last.kind === kind && kind !== 'text' ? last : { key: `${blocks.length}`, kind, paras: kind === 'text' ? parasOf(words) : [], links: [], photos: [] };
      if (block !== last) blocks.push(block);
      return block;
    };
    const photo = photoIn(text);
    if (photo) {
      push('photos', '').photos.push(photoOf(photoRef(photo.address, photo.caption)));
      return;
    }
    // The lines between reference rows stay one paragraph of words.
    let words: string[] = [];
    const flush = (): void => {
      if (words.join('').trim() !== '') push('text', words.join('\n').trim());
      words = [];
    };
    for (const line of text.split('\n')) {
      const ref = refOf(line.trim());
      if (!ref) {
        words.push(line);
        continue;
      }
      flush();
      const block = push('links', '');
      block.links.push({ ...ref, key: `${block.links.length}` });
    }
    flush();
  });
  return { blocks, explained };
};
// The chats that started from a blocker, newest first, as link rows with the time of their last message. Only the record
// links them: the Mac files each reply to a blocker into the chat of the blocker, whose ID is the ID of the blocker
// unless the blocker has a key (team_phones.py, _phone_blocker_thread), and the reply names the blocker (`reply_to`).
// A deleted chat does not show. The Mac names the chat of a blocker after the blocker: such a row says only "Chat".
// A chat whose messages the phone does not hold has no count and no time, and one of which it holds only the newest
// page has no count.
const chatsOf = (s: State, ref: string, title: string, zero: number): Blocker['chats'] => [...s.chats.values()]
  .filter((c) => isAgentThread(c) && !c.archived && (c.thread === ref || (c.answers ?? []).includes(ref)))
  .map((c) => ({ c, at: newestTalk(c), count: useLive && (directOf(c.id)?.messages.length ?? 0) >= SPACE_PAGE ? 0 : c.messages.filter((m) => m.kind !== 'notice' && !m.quiet).length }))
  .sort((a, b) => b.at - a.at)
  .map(({ c, at, count }) => {
    const same = Number.isFinite(at) && c.label.trim() === title.trim();
    return { key: c.id, url: '', title: same ? 'Chat' : c.label, detail: same ? '' : 'Chat', plus: '', minus: '', page: '', at: Number.isFinite(at) ? zero + at : 0, why: '', chat: c.id, count };
  });
// A blocker as the chat shows it, with the answer that the phone holds for it. A blocker of a space (`space`) has no
// Dismiss: the Mac of a space refuses it.
const blockerView = (c: BlockerData, space: boolean, chats: Blocker['chats']): Blocker => {
  const holding = answers.get(c.ref);
  const body = blockerBody(c);
  const gone = c.status === 'dismissed';
  const open = c.status === 'pending' && !c.refreshing && !gone;
  const receipt = receiptOf(c, gone, holding?.sending ? holding.label : '');
  const previews = c.previews.map(photoOf);
  return {
    ref: c.ref, title: c.title, sources: c.sources, diff: c.diff, context: c.context, risk: c.risk, reason: c.reason, stale: c.stale, previews,
    previewsReady: previews.every((p) => p.state === 'ready'), drafts: c.draft ? [c.draft] : [],
    body: body.blocks, chats,
    options: c.options.map((o) => ({ id: o.id, label: o.label, explanation: body.explained.get(o.id) ?? o.explanation, recommended: o.recommended, risk: o.risk, reason: o.reason, approve: o.answer === 'approve',
      task: o.task ?? '', typed: typedOk(c, o) })),
    pending: open, refreshing: c.refreshing && !gone, dismissible: open && !holding && !space, chosen: holding?.option ?? '', chosenLabel: holding?.label ?? '',
    waiting: !!holding && !holding.sending, sending: !!holding?.sending, receipt: receipt.label, mark: receipt.mark, dim: receipt.dim, note: receipt.note,
    outcome: c.status === 'failed' ? c.outcome : '', earlier: c.earlier, revised: c.revised, error: failures.get(c.ref) ?? '',
    revision: c.revision, list: (c.list ?? '').replace(/^./, (x) => x.toUpperCase()), urgent: c.urgent === true,
  };
};

// The blocker of `ref` in the state that the screens read, its chat, and the row of the chat that shows it.
const blockerIn = (s: State, ref: string): { chat: ChatState; blocker: BlockerData; row: string } | null => {
  for (const chat of s.chats.values()) {
    for (const m of chat.messages) if (m.blocker?.ref === ref) return { chat, blocker: m.blocker, row: m.id };
  }
  return null;
};

// The ask of a blocker of a space agent, by the words that the Mac gives the blocker ("<agent> asks you in <team>.") and
// its title: the newest ask of that agent in its direct chats, and the original chat of the
// agent. None for another blocker, or on a Mac that does not mark the asks (no `card` on its messages): Reply in
// chat then opens the blocker's own chat, as before.
const ASKS = /^(.+?) asks you in /;
const askerOf = (s: State, blocker: BlockerData): { chat: string; entry: string } | null => {
  const name = ASKS.exec(blocker.context.join('\n'))?.[1];
  if (!name) return null;
  let found: { chat: string; entry: string; at: number } | null = null;
  for (const c of s.chats.values()) {
    if (c.kind !== 'direct' || !c.id.startsWith('dm-t-') || c.agentName !== name) continue;
    for (const m of c.messages) {
      if (m.kind === 'asked' && m.title === blocker.title.trim() && m.entry && (!found || m.at > found.at)) found = { chat: `dm-${c.directAgent ?? ''}`, entry: m.entry, at: m.at };
    }
  }
  return found && s.chats.has(found.chat) ? { chat: found.chat, entry: found.entry } : null;
};
// The ask that a reply to a blocker answers, for every reply path of a blocker (Inbox, Home, the new chat): its
// direct chat and the entry of the ask. On a Mac without a person the blocker is the ask itself
// (team_phone_cards.py): its `bot_id` is the direct chat and its ID the entry, also when the ask is older than the
// messages that the phone holds. Else the blocker names a space agent, and its title finds the ask (askerOf).
const askedOf = (s: State, ref: string, blocker: BlockerData | null): { chat: string; entry: string } | null => {
  const chat = blockerRows.get(ref)?.bot_id ?? blockerIn(s, ref)?.chat.id ?? '';
  if (s.chats.get(chat)?.kind === 'direct') return { chat, entry: ref };
  return blocker ? askerOf(s, blocker) : null;
};

// MARK: Inbox

// The words of the person's newest reply to a blocker without a choice: a reply in words leaves the blocker open, and its
// card names the words in its `earlier` line. Live, the newest message of this phone that answers the blocker; in the
// demo, the words that replyBlocker and a reply to an ask keep.
const demoReplies = new Map<string, string>();
const repliedWith = (ref: string): string => (useLive
  ? liveSpaces.flatMap((t) => t.directs).flatMap((d) => d.messages).filter((m) => m.this_mac && m.reply_to === ref && m.card !== 'answer').sort((a, b) => b.first - a.first)[0]?.text ?? ''
  : demoReplies.get(ref) ?? '');

// The other members of the space of a blocker (the space of its asker chat, or of the direct chat that a Mac without
// a person names as the chat of the blocker), for Reassign: none in a space whose Mac names no members, and none for a
// blocker that no space agent asks.
const peersOf = (asker: string): string[] => {
  if (!useLive) return asker.startsWith(`dm-t-${demoSpace.room}-`) ? demoSpace.people : [];
  return liveSpaces.find((t) => t.space === directOf(asker)?.space)?.people ?? [];
};

// The blockers that wait, as Inbox shows them: the urgent ones, then the oldest first, then those kept for later. A blocker whose message the
// phone does not hold comes from the Mac's decision. A blocker that its agent refreshes, or that the person dismissed,
// does not show; a choice that waits for its Undo or goes to the Mac keeps its blocker. A blocker that the person
// answered in words stays, and its `earlier` line says so.
const inboxItems = (s: State, zero: number): InboxItem[] => {
  const rows: Array<{ item: InboxItem; at: number; later: number }> = [];
  for (const w of s.waits) {
    const where = blockerIn(s, w.ref);
    const mac = blockerRows.get(w.ref);
    const data = where?.blocker ?? (mac ? blockerOf(mac, blockerRows) : null);
    if (!data) continue;
    const chat = where?.chat ?? s.chats.get(w.chat);
    const shown = blockerView(data, chat?.kind === 'direct' || s.chats.get(mac?.bot_id ?? '')?.kind === 'direct', chatsOf(s, w.ref, data.title, zero));
    if (!shown.pending && !shown.waiting && !shown.sending) continue;
    const said = repliedWith(w.ref);
    const blocker = said === '' ? shown : { ...shown, earlier: `You replied: ${said}` };
    const asker = s.chats.get(mac?.bot_id ?? '')?.kind === 'direct' ? '' : askedOf(s, w.ref, data)?.chat ?? '';
    rows.push({
      item: {
        ref: w.ref, chat: chat?.id ?? w.chat, row: where?.row ?? '', agent: chat?.agentName ?? 'Agent',
        // A blocker of a Mac without a person is the ask itself (team_phone_cards.py): the Mac's answer route takes
        // a typed reply, also for an ask in the chat of a linked member, which a reply_to of this chat cannot name.
        blocker, later: w.later > 0, at: zero + w.at,
        asker, peers: peersOf(asker !== '' ? asker : mac?.bot_id ?? ''),
      },
      at: w.at, later: w.later,
    });
  }
  // An urgent blocker comes first in its group (the owner, 2026-12-07). Home and the pager of a blocker read this one order.
  return rows.sort((a, b) => Number(a.later > 0) - Number(b.later > 0) || Number(b.item.blocker.urgent) - Number(a.item.blocker.urgent) || (a.later > 0 ? a.later - b.later : a.at - b.at)).map((r) => r.item);
};

// The files of the Mac that the photos of a chat and the previews of its blockers show, the newest first.
const filesOf = (chat: ChatState): string[] => {
  const files: string[] = [];
  for (let i = chat.messages.length - 1; i >= 0; i--) {
    const m = chat.messages[i];
    // With the photos in the words of a blocker (blockerBody).
    const written = (m.blocker?.context ?? []).map(photoIn).flatMap((p) => (p ? [photoRef(p.address, p.caption)] : []));
    for (const p of [...m.photos, ...(m.blocker?.previews ?? []), ...written]) if (p.file !== '' && !files.includes(p.file)) files.push(p.file);
  }
  return files;
};
// The files whose copies this launch looked for, and the photos that it loaded, which the view counts.
const looked = new Set<string>();
let mediaCount = 0;
let tidied = false;

const makeFolder = async (storage: Storage, path: string): Promise<void> => {
  try {
    await storage.fs.mkdir(path);
  } catch (error) {
    if ((error as { code?: string }).code !== 'EEXIST') throw error;
  }
};

// The tile and the viewer's copy of a picture, kept for the file of the Mac that it is.
const keepPhoto = async (storage: Storage, file: string, source: string): Promise<void> => {
  await makeFolder(storage, UPLOADS);
  await makeFolder(storage, PHOTOS);
  const tile = await storage.fs.compressImage(source, `${PHOTOS}/${file}-tile.jpg`, { maxDimension: TILE_SIDE, quality: 0.8 });
  const full = await storage.fs.compressImage(source, `${PHOTOS}/${file}.jpg`, { maxDimension: FULL_SIDE, quality: 0.85 });
  kept.set(file, { tile: tile.path, full: full.path });
};

// The bytes of a file of the Mac (a file of a chat with a space agent), which come as they are, not as JSON.
const download = async (path: string): Promise<Uint8Array> => {
  if (!connected()) throw new Error(lastError || 'Your Mac is not connected.');
  const reply = await (tunnel as Tunnel).request('GET', path, headers('GET'));
  if (reply.status !== 200) throw new Error(failureOf(reply));
  return reply.body;
};

// One photo from the Mac into the phone's copies. A connection that ends leaves it missing, so a later answer tries
// again; a file that the Mac refuses or that is no image the phone reads shows that it did not load.
const fetchPhoto = async (storage: Storage, file: string): Promise<void> => {
  // Only a chat with a space agent has files of the Mac (`directPaths`).
  const path = directPaths.get(file);
  if (!path) {
    unloadable.add(file);
    return;
  }
  let bytes: Uint8Array;
  try {
    bytes = await download(path);
  } catch {
    if (connected()) unloadable.add(file);
    return;
  }
  const source = `${PHOTOS}/${file}.download`;
  try {
    await makeFolder(storage, UPLOADS);
    await makeFolder(storage, PHOTOS);
    await storage.fs.atomicWriteFile(source, bytes);
    await keepPhoto(storage, file, source);
  } catch {
    unloadable.add(file);
  } finally {
    await storage.fs.rm(source).catch(() => undefined);
  }
};

// The copies of photos stay in the scratch folder, which iOS may empty; past 400 files, the first look of a launch
// keeps only the ones of the open chat.
const tidyPhotos = async (storage: Storage, chat: ChatState): Promise<void> => {
  if (tidied) return;
  tidied = true;
  try {
    const names = await storage.fs.readdir(PHOTOS);
    if (names.length <= 400) return;
    const keep = new Set(filesOf(chat));
    for (const name of names) {
      if (!keep.has(name.replace(/(-tile)?\.jpg$/, ''))) await storage.fs.rm(`${PHOTOS}/${name}`).catch(() => undefined);
    }
  } catch {
    // No folder yet.
  }
};

// MARK: The search of the bar

// The bar finds the names of chats, blockers and pages in the view. Here it finds the text messages that the phone holds
// and that have every word of the bar, without case (OmniSearch.localMessages): the newest 3 of each chat, the newest
// 12 in all. The words are the bar's own (findWords of app.contract), so every section matches the same words. A long
// search reads in turns of SEARCH_TURN characters of work, because the harness refuses a turn over 100 ms (#599): each
// message costs its length once to lower its case and once for each word, and its plain text costs that again.
const SEARCH_TURN = 200000;
const HITS_PER_CHAT = 3;
const HITS = 12;

// The words of a message as one line (OmniSearch.plain): Markdown leaves only its words, a link only its text, and a
// table the words of its cells. The search matches this text, so a word only in a link's address finds nothing. Each
// step reads each line once: a long line of marks (----x) takes no backtracking, which cost a second at 50,000 characters.
const plainOf = (body: string): string => body.split('\n')
  .map((line) => (line.includes('-') && /^[\s|:-]*$/.test(line) ? '' : line.replace(/^\s*(?:#{1,6}|[-*+>]|\d+\.)\s+/, '')))
  .join(' ').replace(/!?\[([^[\]]*)\]\([^()]*\)/g, '$1').replace(/\*\*|__|`/g, '').replaceAll('|', ' ')
  .split(/\s+/).filter((w) => w !== '').join(' ');

// The line of a found message, from its plain text (plainOf), around the first match (OmniSearch.snippet): 30 characters
// before it, cut at a space, with "…" where the text goes on before it. The row cuts the end. Each word of the search is strong.
const snippetOf = (plain: string, words: string[]): Snippet => {
  let text = plain;
  const at = text.toLowerCase().indexOf(words[0]);
  if (at > 30) {
    const space = text.indexOf(' ', at - 30);
    text = `…${text.slice(space >= 0 && space < at ? space + 1 : at)}`;
  }
  text = Array.from(text).slice(0, 200).join('');
  const lower = text.toLowerCase();
  // A letter whose lower case has another length (İ) leaves the line without strong words.
  const hit = text.split('').map(() => false);
  if (lower.length === text.length) {
    for (const w of words) for (let i = lower.indexOf(w); i >= 0; i = lower.indexOf(w, i + w.length)) hit.fill(true, i, i + w.length);
  }
  const runs: Snippet = [];
  hit.forEach((strong, i) => {
    const last = runs[runs.length - 1];
    if (last && last.strong === strong) last.text += text[i];
    else runs.push({ key: `${runs.length}`, text: text[i], strong });
  });
  return runs;
};

const findMessages = async (s: State, zero: number, query: string, words: string[]): Promise<Found> => {
  const found: Array<{ chat: ChatState; m: Msg; plain: string }> = [];
  let read = 0;
  for (const chat of words.length === 0 ? [] : s.chats.values()) {
    if (chat.archived) continue;
    let kept = 0;
    for (let i = chat.messages.length - 1; i >= 0 && kept < HITS_PER_CHAT; i--) {
      const m = chat.messages[i];
      if (m.kind !== 'text' || m.quiet) continue;
      // The raw words first, as they are cheap; then the plain text, which the line shows.
      const lower = m.body.toLowerCase();
      read += m.body.length * (1 + words.length);
      if (words.every((w) => lower.includes(w))) {
        const plain = plainOf(m.body);
        const plainLower = plain.toLowerCase();
        read += m.body.length * (2 + words.length);
        if (words.every((w) => plainLower.includes(w))) {
          found.push({ chat, m, plain });
          kept += 1;
        }
      }
      if (read < SEARCH_TURN) continue;
      read = 0;
      await pause();
    }
  }
  const messages = found.sort((a, b) => b.m.at - a.m.at).slice(0, HITS)
    .map(({ chat, m, plain }) => ({ id: m.id, chat: chat.id, name: chat.label, at: zero + m.at, runs: snippetOf(plain, words) }));
  return { q: query, messages };
};

// MARK: The pages of the Library

// A page of the Library list (GET /v1/documents, BotDocument), without its content.
// `team` is a page that an agent of another Mac shares; `teams` the spaces this Mac shares the page with (an older Mac
// sends none, and then the page has no share items).
interface LvDocument {
  id: string; key?: string; bot_id: string; title: string; summary?: string | null; version: number; updated_at: string; pinned?: boolean | null;
  team?: { room?: string; name?: string } | null; teams?: { room: string; name: string }[] | null;
}
// The pages of the demo (BotDocument.previews), which page_index.py wrote into assets/demo/pages.
// Delete and a share change the demo's list for the launch.
let demoPages: LvDocument[] = [
  // A page in the newest look (tiles, a chart, a table, a callout), as the one bar's Home pins it.
  { id: 'preview-week', key: 'revenue-week', bot_id: '00000000-0000-4000-8000-000000000003', title: 'Revenue this week', summary: '$95,000, up 6% on last week', version: 1, updated_at: '2026-11-30T12:00:00Z', pinned: true, teams: [] },
  { id: 'preview-revenue', key: 'revenue', bot_id: '00000000-0000-4000-8000-000000000003', title: 'Revenue by category', summary: '$95,000 this month, up 6%', version: 14, updated_at: '2026-09-08T11:00:00Z', teams: [] },
  { id: 'preview-summary', key: 'weekly-summary', bot_id: '00000000-0000-4000-8000-000000000002', title: 'Weekly summary', summary: null, version: 3, updated_at: '2026-09-07T06:00:00Z', pinned: true, teams: [] },
  // The pages of the tabs Grow, Support and Ship, by their keys.
  { id: 'preview-grow', key: 'grow', bot_id: '00000000-0000-4000-8000-000000000003', title: 'Grow', summary: null, version: 1, updated_at: '2026-11-30T12:00:00Z', teams: [] },
  { id: 'preview-support', key: 'support', bot_id: '00000000-0000-4000-8000-000000000002', title: 'Support', summary: null, version: 1, updated_at: '2026-11-30T12:00:00Z', teams: [] },
  { id: 'preview-ship', key: 'ship', bot_id: '00000000-0000-4000-8000-000000000004', title: 'Ship', summary: null, version: 1, updated_at: '2026-11-30T12:00:00Z', teams: [] },
];
// The HTML files of the pages that the phone opened, one for each version (`<id>-<version>-a3[-<kit>].html`: kit is the kit of the Mac that baked the page, a3 is the page file
// that says where its title is, so a copy from an earlier app is read again). Past PAGE_FILES the folder keeps only the page
// that opens.
const PAGES = `${UPLOADS}/pages`;
// The files of chats with space agents that the phone opened (openFile).
const FILES = `${UPLOADS}/files`;
const PAGE_FILES = 20;
// The Library list of the Mac, read again each time the search or Pages opens (`opens`) and for each page that opens.
// Each key of a search and Pages wait for the read of their opening, which they do not start again. The read answers
// why it failed, or nothing.
let pageList: LvDocument[] = [];
// The list as the Mac last sent it. `pageList` is this list with the changes of the person that show at once
// (`pageEdits`): Pin, a share and Delete. A change leaves `pageEdits` when a read that started after the Mac took it
// ends, or at once when the Mac refuses it.
let listedList: LvDocument[] = [];
const pageEdits = new Map<string, { id: string; edit: (d: LvDocument) => LvDocument | null; read: number }>();
let pageEditCount = 0;
// The count of the reads of the list, and the newest read whose answer the list holds: an older answer that ends later
// is not applied.
let listReads = 0;
let listApplied = 0;
const withEdits = (): void => {
  let list = listedList;
  for (const e of pageEdits.values()) list = list.flatMap((d) => (d.id !== e.id ? [d] : [e.edit(d)].filter((x): x is LvDocument => x !== null)));
  pageList = list;
};
// The hash of the page kit of the Mac (`kit` of the list), part of the name of a kept page file. Empty: an older Mac.
let kitOfMac = '';
// The space agents of the list (`team_bots`): the agent of each space page, by its space bot ID.
let pageAgents: { id: string; name: string; team?: { room: string; name: string } | null }[] = [];
// The pages that a link opened by their keys, which the Library does not list (a space page of support-* or todos-*).
const keyedPages = new Map<string, LvDocument>();
const pageOf = (id: string): LvDocument | undefined => (useLive ? pageList : demoPages).find((d) => d.id === id) ?? keyedPages.get(id);
let pageListOpens = -1;
// The spaces of this Mac (GET /v1/team/rooms), read with the list, for the share items of a page. A Mac without spaces,
// or without the route, has none.
let spaceRows: { room: string; name: string; state: string }[] = [];
let pageListRead: Promise<string> = Promise.resolve('');

// `space_name` of GET /v1/state: the name that the space button shows (empty: the name of the paired Mac). The app
// reads no value of `has`: the service sends a fixed set (Service.has), so each screen shows what that set allows.
let macSpace = '';
const takeSpaceName = (snap: Snapshot): void => {
  macSpace = snap.space_name ?? '';
};
const readPageList = async (): Promise<LvDocument[]> => {
  listReads += 1;
  const started = listReads;
  const reply = await (tunnel as Tunnel).request('GET', '/v1/documents', headers('GET', { 'Accept-Encoding': 'gzip' }));
  if (reply.status !== 200) throw new Error(failureOf(reply));
  const listed = (await jsonOf(reply)) as { documents?: LvDocument[]; team_bots?: typeof pageAgents; kit?: string };
  if (started < listApplied) return pageList;
  listApplied = started;
  listedList = listed.documents ?? [];
  for (const [key, e] of pageEdits) if (e.read < started) pageEdits.delete(key);
  withEdits();
  kitOfMac = listed.kit ?? '';
  pageAgents = listed.team_bots ?? [];
  const spacesReply = await (tunnel as Tunnel).request('GET', '/v1/team/rooms', headers('GET')).catch(() => null);
  spaceRows = spacesReply && spacesReply.status === 200 ? ((await jsonOf(spacesReply)) as { rooms?: typeof spaceRows }).rooms ?? [] : [];
  return pageList;
};

// The read of the list for this opening. A read that fails is tried again by the next reader.
const pageListFor = (opens: number): Promise<string> => {
  if (opens !== pageListOpens && connected()) {
    pageListOpens = opens;
    pageListRead = readPageList().then(() => '', (error) => {
      if (pageListOpens === opens) pageListOpens = -1;
      return (error as Error).message || 'The pages did not load.';
    });
  }
  return pageListRead;
};

// The page of a search: the agent that wrote it (`writer`, a chat of the phone or a space agent of another Mac, and
// `author`, its name), else the space of a page of another Mac.
const foundPage = (s: State, d: LvDocument, at: number): FoundPage => ({
  id: d.id, key: d.key ?? '', title: d.title, summary: d.summary ?? '', at, author: writerOf(s, d)?.name ?? d.team?.name ?? '', writer: writerOf(s, d)?.id ?? '',
  pinned: d.pinned === true, fromSpace: d.team != null, space: d.team?.room ?? '', shared: !d.team && (d.teams ?? []).length > 0, shares: sharesOf(d),
  sharedWith: d.team ? '' : (d.teams ?? []).map((t) => t.name).join(', '),
});

// The spaces that a page can go to: the Mac's, or in the demo the Gumroad space of its space preview.
const spacesNow = (): { room: string; name: string; state: string }[] => (useLive ? spaceRows : [{ room: demoSpace.room, name: demoSpace.name, state: 'active' }]);

// The share items of a page (PageShareItem.items): one for each active space of this Mac, Stop for a space that has the
// page, in the order of the names. A space page of another Mac has none, and so has a page of an older Mac.
const sharesOf = (d: LvDocument): FoundPage['shares'] => {
  if (d.team || !d.teams) return [];
  const has = new Set(d.teams.map((t) => t.room));
  const items = spacesNow().filter((r) => r.state === 'active').map((r) => ({ space: r.room, name: r.name, shared: has.has(r.room) }));
  const listed = new Set(items.map((i) => i.space));
  items.push(...d.teams.filter((t) => !listed.has(t.room)).map((t) => ({ space: t.room, name: t.name, shared: true })));
  return items.sort((a, b) => a.name.localeCompare(b.name) || a.space.localeCompare(b.space));
};

// MARK: The layout

// The person's layout (skills/coconut/references/layout.md): one file on the Mac, `layout.json` (`arrangement.json`
// before) in the folder of the Coconut agent, read with GET /v1/arrangement and written whole with PUT; the routes keep
// the old word. The app reads `text`, a step of the text size that a sentence set, and `oneBar`, the layout with no tab
// bar, which counts only in a file of `version` 2: an older file (tabs, a preset, a `oneBar` from before 2026-12-04)
// shows the tab bar and keeps its text size. The app keeps the other fields of the Mac's file as they are. The
// demo, a space without `layout` and a Mac without the route keep the layout on the phone.
interface RawArrangement { version?: number; oneBar?: boolean; text?: string }
const VERSION = 2;
const filed = (value: unknown): boolean => typeof value === 'object' && value !== null && !Array.isArray(value);
const arrangementOf = (value: unknown): RawArrangement => {
  const v = filed(value) ? (value as { version?: unknown; oneBar?: unknown; text?: unknown }) : {};
  const text = String(v.text);
  return { ...(v.version === VERSION && v.oneBar === true ? { version: VERSION, oneBar: true } : {}), ...(TEXT_STEPS.includes(text) && text !== 'normal' ? { text } : {}) };
};
const parsedOf = (json: string): RawArrangement => {
  try {
    return arrangementOf(json === '' ? null : JSON.parse(json));
  } catch {
    return {};
  }
};
// The layout as the view reads it: the text size, the one bar, and the file as JSON (the phone keeps it).
const layoutOf = (a: RawArrangement): Layout => ({ textSize: TEXT_SIZES[a.text ?? 'normal'] ?? 'medium', oneBar: a.oneBar === true, json: JSON.stringify(a) });

// MARK: The one Decisions call of the one bar

// The steps of the text size, as shares of the system's size (Exact's setRootFontSize), so Dynamic Type still counts.
const TEXT_STEPS = ['smaller', 'normal', 'bigger', 'biggest'];
const TEXT_SIZES: Record<string, string> = { smaller: '87.5%', normal: 'medium', bigger: '115%', biggest: '130%' };
// How long the bar waits for the Mac's decision before the words go to the agent as they are.
const DECIDE_WAIT = 2500;

// A change of the layout that a decision names, for the one part that the app changes: the text size, and its reset.
// Anything else answers why it cannot change.
const layoutChange = (a: RawArrangement, element: string, operation: string): RawArrangement | string => {
  if (operation === 'reset_all') return arrangementOf({ ...a, text: 'normal' });
  if (element === 'text_size' && (operation === 'bigger' || operation === 'smaller')) {
    const at = TEXT_STEPS.indexOf(a.text ?? 'normal') + (operation === 'bigger' ? 1 : -1);
    if (at < 0 || at >= TEXT_STEPS.length) return `The text is already at its ${operation === 'bigger' ? 'largest' : 'smallest'} size.`;
    return arrangementOf({ ...a, text: TEXT_STEPS[at] });
  }
  const name = (elementOf(element)?.name ?? 'that part').split(/[;:(]/)[0].trim();
  return `The one bar cannot change ${name} yet.`;
};

// Lines of fields apart by tabs, as the view sends the context.
const fieldsOf = (lines: string): string[][] => lines.split('\n').filter((l) => l.trim() !== '').map((l) => l.split('\t'));

// The demo's decision, with no Mac: the keyword matcher of the layout, an option of the blocker whose label the words
// hold, a place whose name holds a word of the words (not for a question), else work for the agent.
const demoDecision = (sentence: string, blocker: string, options: string, go: string): Record<string, unknown> => {
  const layout = matchLocally(sentence, 'demo');
  if (layout.isLayout) return { action: 'layout', element: layout.element, operation: layout.operation };
  const said = sentence.toLowerCase();
  const option = blocker === '' ? undefined : fieldsOf(options).find(([, label]) => label && said.includes(label.toLowerCase()));
  if (option) return { action: 'answer', option: option[0] };
  // A question is work for the agent, even when it names a place ("How many orders did we get this week?").
  if (said.trim().endsWith('?') || /^(how|what|why|when|who|which|where|is|are|do|did|does|can|could|should|will)\b/.test(said.trim())) return { action: 'ask' };
  const place = placeOf(sentence, go);
  if (place) return { action: 'open', target: place[1], targetKind: place[0] };
  return { action: 'ask' };
};
// The place (`kind`, `id`, `name`) whose name holds a word of four letters or more of the sentence, or whose whole name
// is a word of the sentence ("Open QA").
const placeOf = (sentence: string, go: string): string[] | undefined => {
  const all = sentence.toLowerCase().split(/\W+/);
  const words = all.filter((w) => w.length > 3);
  return fieldsOf(go).find(([, , name]) => name?.trim() && (all.includes(name.trim().toLowerCase()) || words.some((w) => name.toLowerCase().includes(w))));
};
// Words that are surely for the agent, with no blocker in sight: no word of the layout, no name of a place, and no verb
// that asks to go somewhere ("Go to R&D"). Off a blocker only `open` and `layout` can change what the app does with them,
// so they go to the agent with no Decisions call.
const surelyAsk = (sentence: string, go: string): boolean => {
  const own = matchLocally(sentence, 'live');
  return !own.isLayout && own.probabilities.element === 0 && own.probabilities.operation === 0 && !placeOf(sentence, go)
    && !/^\s*(open|go to|show)\b/i.test(sentence);
};

// The file that the last change wrote, until the next read of the Mac's file.
let lastArranged: string | null = null;
// The Mac's file as it was read or last written, with every field, and the text size that the last sentence changed,
// with its value before and the value that this phone wrote (for its Undo).
let rawFile: Record<string, unknown> | null = null;
let undoField: { before: string; after: string } | null = null;
const fieldOf = (a: RawArrangement): string => a.text ?? 'normal';
// The Mac's file as it is now, read just before a change of one field. False when the Mac did not answer: then the
// change does not go, so it never writes over a file that the phone did not read.
// The answer is why there is no fresh read, or '' after one. A Mac that cannot read its own file (`error`) gives no read.
const readRaw = async (): Promise<string> => {
  const silent = 'your Mac did not answer. Try again.';
  if (!connected()) return silent;
  try {
    const reply = await (tunnel as Tunnel).request('GET', '/v1/arrangement', headers('GET'));
    if (reply.status !== 200) return silent;
    const body = (await jsonOf(reply)) as { arrangement?: unknown; error?: unknown };
    if (typeof body.error === 'string') return `your Mac could not read its layout file (${body.error})`;
    rawFile = filed(body.arrangement) ? (body.arrangement as Record<string, unknown>) : null;
    return '';
  } catch {
    return silent;
  }
};
// The text size changed in the Mac's file as it is now, so an agent's other edits stay; a relative step counts from
// that file too. A phone that keeps the layout itself changes its own file. An agent's write between the read and the
// write is lost (docs/exact.md).
const withField = async (live: boolean, local: string, change: (a: RawArrangement) => RawArrangement | string):
    Promise<{ file: Record<string, unknown>; now: RawArrangement; before: string } | string> => {
  const unread = live ? await readRaw() : '';
  if (unread !== '') return `The layout did not change: ${unread}`;
  const current = rawFile ? arrangementOf(rawFile) : parsedOf(local);
  const now = change(current);
  if (typeof now === 'string') return now;
  return { file: { ...(rawFile ?? {}), text: fieldOf(now) }, now, before: fieldOf(current) };
};

// What a page asks the app: one JSON object with a `type`. A link is an http(s) address of at most 2,048 characters,
// with a host and no user name, spaces or control characters. The host is a name whose last label starts with a letter,
// or four numbers of 0 to 255, so a browser reads it as the app shows it (it would read 192.0.513 as 192.0.2.1).
const LINK = /^https?:\/\/([a-z0-9.-]+)(:\d{1,5})?(?:[/?#][^\s\u0000-\u001f\u007f]*)?$/i;
const NAME = /(^|\.)[a-z][a-z0-9-]*\.?$/i;
const IPV4 = /^((25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)$/;
// The host and port of a link that passes these checks, else ''.
const hostOf = (url: string): string => {
  const found = url.length <= 2048 ? LINK.exec(url) : null;
  const name = found ? found[1].toLowerCase() : '';
  return found && (NAME.test(name) || IPV4.test(name)) ? name + (found[2] ?? '') : '';
};
const pageAskOf = (data: string, pageId = ''): PageAsk => {
  const none = { type: '', url: '', host: '', y: 0, line: '', chat: '', page: '' };
  try {
    const ask = JSON.parse(data) as { type?: unknown; url?: unknown; y?: unknown; hidden?: unknown };
    // The outer file of the page (page_index.py) says where the person scrolled, and that a new file has its height.
    if (ask.type === 'scroll' && typeof ask.y === 'number' && Number.isFinite(ask.y)) return { ...none, type: 'scroll', y: Math.max(0, Math.round(ask.y)) };
    if (ask.type === 'ready') return { ...none, type: 'ready' };
    // Whether the large title of the page has scrolled out of sight (page.js): `y` is 1 when it has, else 0; `page` is
    // the page of the frame that said it, which can be a kept frame that no longer shows.
    if (ask.type === 'title' && typeof ask.hidden === 'boolean') return { ...none, type: 'title', y: ask.hidden ? 1 : 0, page: pageId };
    if (ask.type === 'ask') return typeof ask.url === 'string' ? appLink(ask.url, pageId) : none;
    const host = ask.type === 'link' && typeof ask.url === 'string' ? hostOf(ask.url) : '';
    return host === '' ? none : { ...none, type: 'link', url: ask.url as string, host };
  } catch {
    return none;
  }
};

// A link of the app on a page (skills/coconut/references/pages.md): `coconut://page/<key>`, `coconut://chat/<agent>`,
// `coconut://ask[/<agent>]?text=<words>` and `coconut://todo/<id>?answer=<option>`. The agent is a name or an ID. It
// answers what the app does: open a page or a chat at once, or send after the Undo of the line (`line`, and `chat`,
// which a tap on the line opens). Any other link is `unknown`, and the app says so.
const APP_LINK = /^coconut:\/\/(page|chat|ask|todo)(?:\/([^/?#]+))?\/?(?:\?([^#]*))?$/i;
const NOT_KNOWN = 'This page asked for something the app does not know.';
// The agent of a name or an ID: an agent of this Mac (`id`, its chat), or a space agent (`space`, its space ID,
// and its bot ID). None for a name that no agent has.
const agentOf = (s: State, named: string): { id: string; name: string; space: string } | null => {
  const want = named.trim().toLowerCase();
  const own = s.agents.find((p) => p.id === named || p.name.toLowerCase() === want);
  if (own) return { id: own.id, name: own.name, space: '' };
  const pageAgent = pageAgents.find((b) => b.id === named || b.name.toLowerCase() === want);
  if (pageAgent) return { id: pageAgent.id, name: pageAgent.name, space: pageAgent.team?.room ?? '' };
  // A space agent that takes direct messages has its one-to-one chat (`dm-t-<room>-<entry>`), also in the demo.
  const direct = [...s.chats.values()].find((c) => isAgentMain(c) && (c.id === `dm-${named}` || c.agentName.toLowerCase() === want));
  return direct ? { id: direct.id.slice(3), name: direct.agentName, space: direct.id.split('-')[2] ?? '' } : null;
};
// The one-to-one chat with a space agent, when it takes direct messages.
const directWith = (s: State, agent: { id: string; space: string }): string => (agent.space && s.chats.has(`dm-${agent.id}`) ? `dm-${agent.id}` : '');
// The agent that wrote a page: for a space page its space agent, else the agent of its chat.
const writerOf = (s: State, d: LvDocument): { id: string; name: string; space: string } | null => {
  if (d.team) {
    const pageAgent = pageAgents.find((b) => b.id === d.bot_id);
    return pageAgent ? { id: pageAgent.id, name: pageAgent.name, space: d.team.room ?? pageAgent.team?.room ?? '' } : null;
  }
  const chat = s.chats.get(d.bot_id);
  return chat ? { id: chat.id, name: chat.agentName || chat.label, space: '' } : null;
};
const appLink = (url: string, pageId: string): PageAsk => {
  const none = { type: 'unknown', url: '', host: '', y: 0, line: NOT_KNOWN, chat: '', page: '' };
  const found = url.length <= 4096 ? APP_LINK.exec(url) : null;
  if (!found) return none;
  let target = '';
  let query: URLSearchParams;
  try {
    target = decodeURIComponent(found[2] ?? '');
    query = new URLSearchParams(found[3] ?? '');
  } catch {
    return none;
  }
  const kind = found[1].toLowerCase();
  const s = ensure();
  if (kind === 'page') {
    if (!/^[a-z0-9][a-z0-9-]{0,63}$/.test(target)) return none;
    // A key that the Library lists opens that page; another key asks the Mac, which also finds a hidden space page.
    const listed = (useLive ? pageList : demoPages).find((d) => d.key === target);
    return { ...none, type: 'page', url, line: '', page: listed ? listed.id : useLive ? target : '' };
  }
  if (kind === 'chat') {
    const agent = agentOf(s, target);
    // A space agent opens in its one-to-one chat. One that takes no direct messages opens nothing.
    const chat = !agent ? '' : agent.space ? directWith(s, agent) : agent.id;
    return chat && s.chats.has(chat) ? { ...none, type: 'chat', url, line: '', chat } : none;
  }
  if (kind === 'ask') {
    const words = (query.get('text') ?? '').trim();
    const page = pageOf(pageId);
    const agent = target ? agentOf(s, target) : page ? writerOf(s, page) : null;
    if (!agent || words === '' || words.length > 4000) return none;
    return { ...none, type: 'ask', url, line: `Sent to ${agent.name}`, chat: agent.space ? directWith(s, agent) : agent.id };
  }
  const where = blockerIn(s, target);
  const choice = (query.get('answer') ?? '').trim().toLowerCase();
  const option = where?.blocker.status === 'pending' ? where.blocker.options.find((o) => o.id.toLowerCase() === choice || o.label.toLowerCase() === choice) : undefined;
  if (!where || !option) return none;
  return { ...none, type: 'blocker', url, line: `Answered: ${option.label}`, chat: where.chat.id };
};

// A page that did not open, and why. `old` is a Mac whose service has no route for pages.
const pageFailed = (id: string, title: string, error: string, old = false, gone = false): PageFile => ({ id, key: '', title, path: '', error, old, gone });
// The open page reads the Mac again when a page changed, at most once in PAGE_EVERY, so a page that its agent saves
// every few seconds does not reload at each save. The last read of a page wins: a change in the wait is not lost.
const PAGE_EVERY = 4000;
let pageGate = { id: '', open: Promise.resolve() };

// The folder of pages holds the newest version of each page, and at most PAGE_FILES files.
const tidyPages = async (storage: Storage, id: string, keep: string): Promise<void> => {
  const names = await storage.fs.readdir(PAGES).catch((): string[] => []);
  const many = names.length > PAGE_FILES;
  for (const name of names) {
    const path = `${PAGES}/${name}`;
    if (path !== keep && (many || name.startsWith(`${id}-`))) await storage.fs.rm(path).catch(() => undefined);
  }
};

// A new chat with a space agent (the pencil's menu): its first Send starts it on the Mac (`thread: "new"`), and
// the chat takes the place of the new chat. A Mac without chats gets the words in the one chat
// with the agent, with no error shown, as a Mac that takes no new chat of an agent of its own. Reply in chat of a blocker
// of the agent (`ref`) starts it as the answer to the ask (`reply_to`), and the Mac closes the blocker.
// The send of a new chat that no answer ended: its key and its uploaded files, kept for the retry (startThread).
// The empty chat that a send of the bar made on the Mac before its upload or message failed, for the retry (startChat).
// One record for the send of a new chat, whichever path it takes: its key, its uploaded files and the chat that it made.
// Each send that no answer ended has its own record, so a second send never takes the key of the first.
type StartAgain = { sig: string; key: string; chatKey: string; ids: string[] | null; got: string[]; chat: string };
const startAgain = new Map<string, StartAgain>();
const startOf = (sig: string): StartAgain => {
  const kept = startAgain.get(sig) ?? { sig, key: crypto.randomUUID(), chatKey: crypto.randomUUID(), ids: null, got: [], chat: '' };
  startAgain.set(sig, kept);
  if (startAgain.size > 8) startAgain.delete(startAgain.keys().next().value as string);
  return kept;
};
// A refusal of the Mac ends the send: the next try takes new keys and uploads again, in the chat that it made. A cut keeps all of it.
// The files that the Mac took before a refused upload stay taken; a refused message uploads them all again.
const startRefused = (again: StartAgain, error: unknown): void => {
  if (!cut(error)) Object.assign(again, { key: crypto.randomUUID(), chatKey: crypto.randomUUID(), ids: null, got: again.ids ? [] : again.got });
};
// Whether the Mac of a space agent takes chats of it: 200 yes, 404 no (an older Mac), else it throws, and the send waits.
const takesThreads = async (d: LiveDirect): Promise<boolean> => {
  if (d.thread !== '') return true;
  if (!(await until(connected))) throw new Error(lastError || 'Your Mac is not connected.');
  const path = `/v1/team/rooms/${encodeURIComponent(d.space)}/directs/${encodeURIComponent(d.other)}/threads`;
  const status = (await (tunnel as Tunnel).request('GET', path, headers('GET'))).status;
  if (status !== 200 && status !== 404) throw new Error('Your Mac did not answer. Try again.');
  return status === 200;
};
const startThread = async (s: State, main: ChatState, words: string, at: number, ref: string, store: Store, storage: Storage, native: NativeModule | null | undefined, files: PickedFile[], photos: string[], heading: string): Promise<{ id: string }> => {
  const directAgent = main.directAgent ?? main.id.slice(3);
  const held = ref === '' ? null : blockerIn(s, ref)?.blocker ?? (blockerRows.get(ref) ? blockerOf(blockerRows.get(ref) as LvDecision, blockerRows) : null);
  const asked = ref === '' ? null : askedOf(s, ref, held);
  const askedEntry = asked && asked.chat === main.id ? asked.entry : '';
  s.counter += 1;
  let thread = `demo${s.counter}`;
  if (useLive) {
    const direct = directOf(main.id);
    if (!direct) return { id: '' };
    // A space agent with no chat yet has no thread in the list, so the Mac says whether it takes chats (GET .../threads).
    let threads = true;
    try {
      threads = await takesThreads(direct);
    } catch (error) {
      lastError = failed(error);
      return { id: '' };
    }
    if (!threads) {
      // Reply in chat of a blocker answers its ask in the one chat, so the Mac closes the blocker there too.
      // The entry goes as `reply_to` also when the phone does not hold the ask.
      const asking = askedEntry ? main.messages.find((m) => m.entry === askedEntry)?.id ?? '' : '';
      if ((await sources.queueMessage([main.id, words, files, photos, at, asking], store, storage, native)).id === '') return { id: '' };
      const queued = unsent.get(main.id);
      if (queued && askedEntry) queued.reply = askedEntry;
      return (await sources.sendMessage([main.id], store, storage, native)).ok ? { id: main.id } : { id: '' };
    }
    // Files go up first, one upload each, and only to a Mac that takes them (`direct_files`).
    if (files.length > 0 && direct.files !== true) return { id: '' };
    let again: StartAgain | null = null;
    let first: LvDirectMessage | undefined;
    try {
      const spaceBase = `/v1/team/rooms/${encodeURIComponent(direct.space)}`;
      // A retry of the same send, after an answer that was lost, keeps its key and its uploaded files, so the Mac
      // starts one chat and one run (a key of the Mac saves its reply).
      const sig = `${direct.space}|${directAgent}|${ref}|${words}|${files.map((f) => f.path).join(',')}`;
      again = startOf(sig);
      again.ids ??= files.length === 0 ? [] : await upload(storage, words, files, photos, spaceFile(spaceBase), again.got);
      const ids = again.ids;
      const made = (await write('POST', `${spaceBase}/directs/${encodeURIComponent(directAgent)}/messages`, {
        text: words, thread: 'new', ...(askedEntry ? { reply_to: askedEntry } : {}), ...(ids.length > 0 ? { files: ids } : {}),
      }, again.key)) as { thread?: string; message?: LvDirectMessage };
      if (!made.thread) return { id: '' };
      thread = made.thread;
      first = made.message;
      startAgain.delete(sig);
    } catch (error) {
      lastError = failed(error);
      if (again) startRefused(again, error);
      return { id: '' };
    }
    // The Mac has the message and answers it as the chat shows it, so the chat opens with no read of the spaces: the
    // chat is routable from this answer, with the file capability of its agent, until a read of the spaces lists it
    // (`wrote`: a read that started before cannot take it off).
    wrote();
    if (!directOf(threadChatId(directAgent, thread))) {
      liveSpaces.find((t) => t.space === direct.space)?.directs.push({ ...direct, id: threadChatId(directAgent, thread), thread, title: heading, messages: [], unread: 0, typing: false, blockerChat: false });
    }
    if (first) await tookMessage(direct, { thread, message: first });
    if (latest) liveState = fromSnapshot(latest);
    version += 1;
  }
  const id = threadChatId(directAgent, thread);
  const state = ensure();
  // Until the Mac lists it (and always in the demo), the chat is its first message.
  if (!state.chats.get(id)?.messages.length) {
    const quote = held && askedEntry ? { quote: held.title, quoteAuthor: main.agentName } : {};
    const sentAt = localAt(state, at);
    state.chats.set(id, named({
      ...main, id, title: heading, label: heading,
      messages: [...(words === '' ? [] : [message(`${id}-1`, 'text', true, sentAt, words, { reads: true, entry: thread, ...quote })]), ...fileRows(`${id}-f`, sentAt, files)],
      // The demo's agent answers (demoReply) a send of the bar, so its sign shows from the first message. A reply to a blocker has no answer.
      run: useLive || ref !== '' ? null : { startedAt: sentAt, phase: PHASES.working, detail: '' }, unread: 0, readMark: '',
      archived: false, directAgent, thread, answers: askedEntry ? [askedEntry] : [],
    }));
  }
  // The words leave the blocker open, as on the Mac (team_phone_cards.py): its card names them.
  if (!useLive && held && askedEntry) demoReplies.set(ref, words);
  return { id };
};

// Delete of a chat with a space agent (PUT <chat>/threads/<id>), and its Restore. The list of the Mac leaves an archived
// chat out, so the phone keeps it under Deleted chats until the list shows it again. A restored chat reads its own
// newest page (one request), not every space. It answers '' when the Mac took it, else why not.
const archiveThread = async (chat: ChatState, on: boolean): Promise<string> => {
  if (useLive) {
    const direct = directOf(chat.id);
    if (!direct) return 'Your Mac did not take it.';
    const base = `/v1/team/rooms/${encodeURIComponent(direct.space)}/directs/${encodeURIComponent(direct.other)}`;
    try {
      await write('PUT', `${base}/threads/${encodeURIComponent(direct.thread)}`, { archived: on });
    } catch (error) {
      return failed(error);
    }
    wrote();
    if (on) archivedThreads.set(chat.id, direct);
    else {
      archivedThreads.delete(chat.id);
      const messages = tunnel ? await threadMessages(askingAtMost(tunnel, 1), base, direct.thread, chat.id).catch((): LvDirectMessage[] => []) : [];
      // A read of the spaces that listed the chat meanwhile has its newer state; a page that failed keeps the old messages.
      const space = liveSpaces.find((t) => t.space === direct.space);
      if (space && !space.directs.some((d) => d.id === chat.id)) space.directs.push({ ...direct, messages: messages.length > 0 ? messages : direct.messages, unread: 0, typing: false });
    }
    rebuild();
  } else {
    chat.archived = on;
  }
  version += 1;
  return '';
};

// MARK: Notifications

// The person's notification settings, the same on each device of the Mac (notification_settings.py), as the last read of
// GET /v1/state/settings or the last answer of PUT /v1/settings/notifications gave them. Undefined: not read yet. Null:
// the Mac sent none, so it is older than them.
// `people` is null in a space with no chat of people (a member of a Mac without a person): the row is not offered.
type NotifySettings = { paused_until: string | null; people: string | null; agents: string; github?: string | null; mail?: string | null };
// The work hours of this iPhone (push_schedule.py), as GET /v1/device/push answers them.
type Schedule = { enabled: boolean; start: string; end: string; timezone: string; weekdays: number[]; outside: string };
let macNotify: NotifySettings | null | undefined;
// GET /v1/device/push and whether the Mac has a GitHub login and a Google connection, read once for each opening of the
// screen (`notifyRound`).
let macSchedule: Schedule | null = null;
// The choices of Notifications that wait for the Mac, over `macNotify` and `macSchedule`.
const notifyPending: Pending<NotifySettings> = new Set();
const schedulePending: Pending<Schedule> = new Set();
// The work hours, as the Mac confirmed them or before it says any, and as the screen shows them.
const hoursOf = (zone: string): Schedule => macSchedule ?? { enabled: false, start: '09:00', end: '18:00', timezone: zone, weekdays: [1, 2, 3, 4, 5, 6, 7], outside: 'urgent' };
let githubConnected: boolean | undefined;
let googleConnected: boolean | undefined;
let notifyRead = -1;
// The last registration of this run (registerPhonePush): a change of the work hours sends it again with them, since
// PUT /v1/device/push needs the token, and the route of the relay when the Mac keeps one (push.py registration).
let lastPush: { subscription: PushSubscription; config: PushConfig; environment: 'development' | 'production'; route?: RelayRoute } | null = null;
// The demo's settings, changed in memory.
const demoNotify: NotifySettings = { paused_until: null, people: 'all', agents: 'all', github: 'mentions', mail: 'important' };
const demoSchedule: Schedule = { enabled: true, start: '09:00', end: '18:00', timezone: '', weekdays: [1, 2, 3, 4, 5, 6, 7], outside: 'urgent' };
const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

// "9:00" for "09:00" (NotificationSentence.time).
const clockText = (hhmm: string): string => {
  const [h, m] = hhmm.split(':');
  return `${Number(h)}:${m ?? '00'}`;
};
// "Every day", "Weekdays", "Weekends", "None" or "Mon, Wed" (NotificationSchedule.summary).
const daysSummary = (days: number[]): string => {
  const chosen = [...new Set(days)].filter((d) => d >= 1 && d <= 7).sort();
  if (chosen.length === 7) return 'Every day';
  if (chosen.join() === '1,2,3,4,5') return 'Weekdays';
  if (chosen.join() === '6,7') return 'Weekends';
  if (chosen.length === 0) return 'None';
  return chosen.map((d) => WEEKDAYS[d - 1].slice(0, 3)).join(', ');
};
// "9:00–18:00, every day", with the city of the zone when it is not the phone's (NotificationSentence.workHours).
const hoursText = (s: Schedule, zone: string): string => {
  const summary = daysSummary(s.weekdays);
  const days = summary === 'Every day' ? 'every day' : summary === 'Weekdays' || summary === 'Weekends' ? summary.toLowerCase() : summary;
  let text = `${clockText(s.start)}–${clockText(s.end)}, ${days}`;
  if (s.timezone && s.timezone !== zone) text += `, ${(s.timezone.split('/').pop() ?? s.timezone).replaceAll('_', ' ')} time`;
  return text;
};
// "Paused until 14:30", with the day when the pause ends on another day (NotificationSettings.pauseText).
const pauseTextOf = (end: number, now: number, zone: string, locale: string): string => {
  try {
    const day = (t: number) => new Intl.DateTimeFormat(locale, { timeZone: zone, year: 'numeric', month: 'numeric', day: 'numeric' }).format(t);
    const weekday = day(end) === day(now) ? '' : `${new Intl.DateTimeFormat(locale, { timeZone: zone, weekday: 'long' }).format(end)} `;
    return `Paused until ${weekday}${new Intl.DateTimeFormat(locale, { timeZone: zone, timeStyle: 'short' }).format(end)}`;
  } catch {
    return `Paused until ${new Date(end).toISOString().slice(11, 16)} UTC`;
  }
};
// The end of a pause (NotificationSettings.Pause.end): tomorrow and next week start at 9:00 here, next week on Monday.
const pauseEndOf = (choice: string, now: number, offset: number): number => {
  if (choice === '30m') return now + 30 * MINUTE;
  if (choice === '1h') return now + HOUR;
  if (choice === '2h') return now + 2 * HOUR;
  const local = now + offset * MINUTE;
  const tomorrow = Math.floor(local / DAY) * DAY + DAY;
  const days = choice === 'week' ? (8 - new Date(tomorrow).getUTCDay()) % 7 : 0;
  return tomorrow + days * DAY + 9 * HOUR - offset * MINUTE;
};
// The times that Start and End offer: each half hour, and the one of the Mac when it is another.
const timesOf = (s: Schedule): { value: string; title: string; chosen: boolean }[] => {
  const values = Array.from({ length: 48 }, (_, i) => `${String(Math.floor(i / 2)).padStart(2, '0')}:${i % 2 ? '30' : '00'}`);
  for (const v of [s.start, s.end]) if (!values.includes(v)) values.push(v);
  return values.sort().map((value) => ({ value, title: clockText(value), chosen: false }));
};
// A read of the Mac for the screen that keeps what it had when it fails.
const readOr = async <T>(path: string, fallback: T): Promise<T> => {
  try {
    return (await write('GET', path, new Uint8Array())) as T;
  } catch {
    return fallback;
  }
};

// One try of the relay route and, when the route or the token changed, one registration with the Mac. `force` asks the
// relay again after an earlier failure (relayOrDirect).
const pushNow = async (subscription: PushSubscription, environment: 'development' | 'production', deviceId: string,
  appId: string, store: Store, force: boolean): Promise<void> => {
  const token = subscription.apple?.deviceToken ?? '';
  const config = (await write('GET', '/v1/push/config', new Uint8Array())) as PushConfig;
  const route = await relayOrDirect({
    relay: RELAY, appId, fetch, attest, resetAttestation, keys: () => newKeys(), random,
    get: () => store.get(PUSH), set: (value) => store.set(PUSH, value),
  }, deviceId, token, environment, config, force);
  const signed = [deviceId, token, environment, route?.route_id ?? '', route?.send_token ?? ''].join(':');
  lastPush = { subscription, config, environment, route };
  if (signed === pushedAs) return;
  await registerPush(write, subscription, config, environment, route);
  pushedAs = signed;
  // The Mac knows this phone only now: ask again what it can use to reach it (`route`, `direct`).
  if (!route && lastPush) lastPush.config = (await write('GET', '/v1/push/config', new Uint8Array())) as PushConfig;
};

// MARK: Issues

// The inbox of the member (docs/issues.md): the open issues and pull requests that the search of the member finds on
// GitHub, as the Mac reads them. The phone asks only the Mac, never GitHub. A Mac that sends no `issues` has no inbox.
type Issues = Result<'loadIssues'>;
type Issue = Issues['items'][number];
type IssueComments = Result<'loadIssueComments'>;
// An item with its time: an ISO time of the Mac (`updated_at`, `created_at`), or in the demo `at`, milliseconds from the launch.
type IssueRow = LvIssue & { at?: number };
type IssueSaid = LvIssueComment & { at?: number };
// The item of each act that the Mac took (null: closed), until a list of the Mac shows the same, or three lists after it.
const issueActs = new Map<string, { item: LvIssue | null; left: number }>();
// A checkbox that the person ticked or cleared, by `<id> <index>`, until the Mac answers each of its acts (`n`).
const issueTicks = new Map<string, { checked: boolean; n: number }>();
// The Idempotency-Key of an act, by its request, until the Mac answers it: the same act again after a cut writes once.
const issueKeys = new Map<string, string>();
// The answer of POST /v1/issues/act: the item after the write, or `closed`.
type IssueAnswer = { id?: string; closed?: boolean; item?: LvIssue | null };
// One act on an issue, and the one try that follows a cut, with the same `Idempotency-Key` (as answerSent).
const issueActSent = async (body: Record<string, unknown>, key: string): Promise<IssueAnswer> => {
  try {
    return (await write('POST', '/v1/issues/act', body, key)) as IssueAnswer;
  } catch (error) {
    if (!cut(error)) throw error;
    return (await write('POST', '/v1/issues/act', body, key)) as IssueAnswer;
  }
};
// A list of the Mac came: an act whose item the list shows as the act left it is done.
const issuesRead = (snap: Snapshot): void => {
  for (const [id, act] of issueActs) {
    const now = (snap.issues ?? []).find((i) => i.id === id);
    act.left -= 1;
    if (act.left <= 0 || (act.item === null ? !now : !!now && now.updated_at >= act.item.updated_at)) issueActs.delete(id);
  }
};
// The demo's inbox: an issue with a task list, a pull request, and an issue with a comment. Its acts change it in memory.
let demoInbox: { items: IssueRow[]; said: Map<string, IssueSaid[]>; count: number } | null = null;
const demoIssues = (): NonNullable<typeof demoInbox> => {
  if (demoInbox) return demoInbox;
  const issue = (number: number, at: number, title: string, body: string, extra: Partial<IssueRow> = {}): IssueRow => ({
    id: `example/store#${number}`, repo: 'example/store', number, url: `https://example.com/store/issues/${number}`, pull_request: false, title, body,
    tasks: issueTasks(body), state: 'open', labels: [], assignees: [], author: 'gumclaw', comments: 0, created_at: '', updated_at: '', at, ...extra,
  });
  const items = [
    issue(412, -40 * MINUTE, 'Choose what goes out with the refund email',
      'Two sellers got the Friday refund twice. I reversed the second refund of each and wrote the email to both.\n\nTick what I should do with it:\n\n'
      + '- [x] Send the email to both sellers\n- [ ] Add the date of the next payout\n- [ ] Post a note on the status page', { labels: ['support'] }),
    issue(408, -3 * HOUR, 'Keep the idempotency key on a payout retry',
      'A retry after a timeout made a new key, so a payout could go twice. This keeps the first key.\n\nAll 212 payout specs pass. Merge it on GitHub when you have read it.',
      { pull_request: true, url: 'https://example.com/store/pull/408', labels: ['payouts'] }),
    issue(397, -26 * HOUR, 'Which day should the weekly sales report go out?',
      'The report goes out on **Monday at 09:00 UTC** now.\n\nComment with the day you want, or close this issue to keep Monday.', { comments: 1 }),
  ];
  const said = new Map<string, IssueSaid[]>([['example/store#397', [
    { id: 'demo-1', author: 'gumclaw', body: 'Most sellers open the report on Tuesday morning, so Tuesday is my suggestion.', url: '', created_at: '', at: -25 * HOUR },
  ]]]);
  demoInbox = { items, said, count: 0 };
  return demoInbox;
};
// The checkboxes of a body, as the Mac counts them (team_issues.py, `tasks`): a checkbox inside a code block is text.
const ISSUE_TASK = /^\s*[-*+] \[([ xX])\] (.*)$/;
const issueLines = (body: string): { line: string; task: RegExpExecArray | null }[] => {
  let fenced = false;
  return body.replace(/\r\n?/g, '\n').split('\n').map((line) => {
    if (/^(```|~~~)/.test(line.trimStart())) {
      fenced = !fenced;
      return { line, task: null };
    }
    return { line, task: fenced ? null : ISSUE_TASK.exec(line) };
  });
};
const issueTasks = (body: string): LvIssueTask[] => issueLines(body).filter((l) => l.task)
  .map((l, index) => ({ index, text: (l.task as RegExpExecArray)[2].trim(), checked: (l.task as RegExpExecArray)[1] !== ' ' }));
// The body without its task list: the page draws the checkboxes themselves, under the words.
const issueWords = (body: string): string => issueLines(body).filter((l) => !l.task).map((l) => l.line).join('\n').trim();
// The items that the screens show now: the Mac's list with the acts that it does not show yet, or the demo's.
const issueRows = (): IssueRow[] => {
  if (!useLive) return demoIssues().items;
  return ((latest ?? keptSnap)?.issues ?? []).flatMap((i) => {
    const act = issueActs.get(i.id);
    return !act ? [i] : act.item ? [act.item] : [];
  });
};
// The name of an item in a route and in a testId: its ID without the `/` and the `#`.
const issueKey = (id: string): string => id.replace(/[/#]/g, '--');
const issueView = (i: IssueRow, zero: number): Issue => {
  const tasks = (i.tasks ?? []).map((t) => ({ index: t.index, text: t.text, label: t.text.replace(/\*\*|__|`/g, ''), checked: issueTicks.get(`${i.id} ${t.index}`)?.checked ?? t.checked }));
  return {
    id: i.id, key: issueKey(i.id), repo: i.repo.slice(i.repo.indexOf('/') + 1), number: i.number, url: i.url, pullRequest: i.pull_request === true, title: i.title,
    body: parasOf(issueWords(i.body ?? '')), tasks, done: tasks.filter((t) => t.checked).length, labels: i.labels ?? [], author: i.author ?? '',
    comments: i.comments ?? 0, at: i.at !== undefined ? zero + i.at : parse(i.updated_at || i.created_at),
  };
};

const sources: Sources = {
  // The kept state is read here, before the first screen, so a launch shows the last Home while the Mac connects.
  loadSaved: async (_args, store, storage) => {
    await openKept(store, storage);
    const saved = loadPairing(store);
    return { paired: saved !== null, macName: saved?.macName ?? '', deviceId: saved?.deviceId ?? '' };
  },

  // The APNs token of @exact/push to the Mac, with a route of the relay when the Mac has the relay and the relay takes
  // this build (PushRegistration.sync), else with no route (relayOrDirect). It runs again when the
  // token changes and when the connection opens; a token the Mac has already got from this run of the app is not sent
  // again. The environment is App Attest's, which comes from the same provisioning profile as aps-environment: a
  // development profile (a build installed by cable) gives development. The app id is the bundle id of the installed
  // binary (com.gumroad.coconut from TestFlight, else the id of app.json or of scripts/exact-own-id.sh): the relay
  // checks App Attest against it and uses it as the APNs topic.
  registerPhonePush: async ([subscription, status, force], store) => {
    const apple = (subscription as PushSubscription | null)?.apple;
    const token = apple?.deviceToken ?? '';
    const saved = loadPairing(store);
    if (!apple || !token || !saved) return { ok: false };
    const environment = (status as { apple?: { environment?: string } | null })?.apple?.environment === 'development' ? 'development' : 'production';
    // `force` (the Notifications screen opens, Try again) asks again only for a phone that has no route after a failure.
    if (force && (!lastPush || lastPush.route || !pushFault())) return { ok: false };
    await pushNow(subscription as PushSubscription, environment, saved.deviceId, apple.appId, store, force as boolean);
    return { ok: true };
  },

  // The Notifications screen and the row of You that opens it. The settings of the Mac come with its settings
  // (readSettings); the work hours of this iPhone, and whether the Mac has GitHub and Gmail, are read once for each
  // opening (`round`). `minute` is the minute since launch, so a pause that ended shows as ended.
  loadNotify: async ([live, _version, round, minute, zone, locale, zero], store): Promise<Notify> => {
    const now = zero + minute * MINUTE;
    let settings: NotifySettings | null | undefined = demoNotify;
    let schedule: Schedule = { ...demoSchedule, timezone: demoSchedule.timezone || zone };
    let github = true, mail = false, registered = true, error = '', cut = false, why = '', sure = false;
    if (live) {
      if (round !== notifyRead) {
        notifyRead = round;
        // The four reads go side by side.
        const [read, status, github, google] = await Promise.all([
          macNotify === undefined ? readOr<{ notifications?: NotifySettings | null } | null>('/v1/state/settings', null) : null,
          readOr<{ schedule?: Schedule } | null>('/v1/device/push', null),
          readOr<{ connected?: boolean } | null>('/v1/settings/github', null),
          readOr<{ connected?: boolean } | null>('/v1/settings/google', null),
        ]);
        if (read && macNotify === undefined) macNotify = read.notifications ?? null;
        if (status?.schedule) macSchedule = status.schedule;
        githubConnected = github?.connected;
        googleConnected = google?.connected;
      }
      // No path that the app knows of: the phone has no route, the relay route failed (the reason), and the Mac does not
      // say that it sends direct. A Mac that says `route` and `direct` false is sure (noRouteSure); an older Mac says nothing.
      why = pushFault();
      cut = lastPush !== null && !lastPush.route && why !== '' && lastPush.config.route !== true && lastPush.config.direct !== true;
      sure = cut && lastPush?.config.direct === false;
      settings = macNotify ? withPending(macNotify, notifyPending) : macNotify;
      if (settings === undefined) error = lastError || 'Your Mac is not connected.';
      schedule = withPending(hoursOf(zone), schedulePending);
      github = settings?.github != null && githubConnected !== false;
      mail = settings?.mail != null && googleConnected === true;
      registered = lastPush !== null;
    }
    const pauseEnd = settings?.paused_until ? Date.parse(settings.paused_until) || 0 : 0;
    const outside = schedule.enabled ? schedule.outside : 'same';
    const hours = hoursText(schedule, zone);
    return {
      noRoute: cut, noRouteSure: sure, noRouteReason: cut ? why : '', ready: settings !== undefined, error, known: settings != null, pauseEnd, pauseText: pauseEnd ? pauseTextOf(pauseEnd, now, zone, locale) : '',
      people: settings?.people === null ? '' : settings?.people ?? 'all', agents: settings?.agents ?? 'all',
      github: github ? settings?.github ?? 'mentions' : '', mail: mail ? settings?.mail ?? 'important' : '',
      registered, outside, start: schedule.start, end: schedule.end, hours, times: timesOf(schedule),
      days: WEEKDAYS.map((name, i) => ({ value: String(i + 1), title: name, chosen: schedule.weekdays.includes(i + 1) })),
      detail: outside === 'same' ? 'At any time' : `Work hours ${hours}`,
    };
  },

  // A new pairing code and its box on the relay, which keeps it for 10 minutes.
  pairCode: async () => {
    box = newBox();
    setup = null;
    try {
      const made = await boxRequest('PUT');
      if (made.status === 201 || made.status === 200) return { code: box.code, id: box.id, error: '' };
      return { code: '', id: '', error: made.status === 429 ? 'Coconut is busy. Wait one minute, then make a new code.' : `Coconut could not make a code (error ${made.status}).` };
    } catch {
      return { code: '', id: '', error: 'This iPhone is not online. Check the connection, then make a new code.' };
    }
  },

  // Waits up to 25 seconds for the setup that the Mac seals into the box, then opens it.
  pairWait: async ([id]) => {
    const state = (status: string, macName = '', error = '') => ({ status, id, macName, error });
    if (!box || box.id !== id) return state('expired');
    if (setup) return state('ready', setup.name);
    try {
      const got = await boxRequest('GET', '?wait=25');
      if (got.status === 204) return state('waiting');
      if (got.status === 404) return state('expired');
      if (got.status !== 200) return state('error', '', `Coconut could not check the code (error ${got.status}).`);
      const opened = await openBox(box, new Uint8Array(await got.arrayBuffer()), pause);
      await boxRequest('DELETE').catch(() => undefined);
      if (!opened) return state('error', '', 'The answer from your Mac did not open. Make a new code.');
      if (opened.relay !== RELAY) return state('error', '', 'This Mac uses another Coconut server, which this app cannot reach.');
      setup = opened;
      return state('ready', opened.name);
    } catch {
      // A long poll that the network dropped: the next poll asks again.
      return state('waiting');
    }
  },

  // A pairing link of the Mac (`coconut pair-link`), which the person pasted or the camera opened: it is the setup,
  // as the answer in the box is, so `pairWait` says ready for the code that shows. `now` is the phone's clock in ms.
  pairLink: async ([link, now]) => {
    const got = parseSetup(String(link));
    if (!got) return { ok: false, error: 'This is not a pairing link. Copy the whole link from your Mac.' };
    if (got.relay !== RELAY) return { ok: false, error: 'This Mac uses another Coconut server, which this app cannot reach.' };
    if (got.expires * 1000 < Number(now)) return { ok: false, error: 'This link ended. Make a new one on your Mac.' };
    if (!box) return { ok: false, error: 'This iPhone is not ready to pair. Try again.' };
    setup = got;
    return { ok: true, error: '' };
  },

  // The socket ticket of a round: with the pairing ticket of the setup, or with the client token of the saved pairing.
  prepare: async ([key], store, storage) => {
    roundKey = key;
    try {
      let next: Plan;
      let authorization: string;
      if (key.startsWith('pair:')) {
        if (!setup) throw new Error('This code no longer works.');
        pairKeys = pairKeys ?? (await newKeys(pause));
        next = { kind: 'pair', route: setup.route, macKey: setup.macKey, keys: pairKeys, psk: pairingPsk(setup.secret) };
        authorization = `Ticket ${relayTicket(setup.secret)}`;
      } else {
        const saved = loadPairing(store);
        const macKey = saved ? fromBase64Url(saved.macKey) : null;
        const privateKey = saved ? fromBase64Url(saved.privateKey) : null;
        const publicKey = saved ? fromBase64Url(saved.publicKey) : null;
        if (!saved || !macKey || !privateKey || !publicKey) throw new Error('Pair this phone with your Mac.');
        next = { kind: 'token', route: saved.route, macKey, keys: { privateKey, publicKey }, psk: null };
        authorization = `Bearer ${saved.client}`;
      }
      const minted = await fetch(`${RELAY}/v1/tunnels/${next.route}/client-ticket`, { method: 'POST', headers: { Authorization: authorization }, exactTimeout: PATIENCE });
      if (minted.status === 401 || minted.status === 404) {
        if (next.kind === 'token') forget(store, storage);
        throw new Error(next.kind === 'token' ? 'This phone is no longer paired with your Mac.' : 'This code no longer works.');
      }
      if (!minted.ok) throw new Error(minted.status === 429 ? 'Coconut is busy and tries again soon.' : `Coconut could not connect (error ${minted.status}). It tries again soon.`);
      const { ticket } = (await minted.json()) as { ticket: string };
      tickets.clear();
      tickets.set(key, { ticket, plan: next });
      return key;
    } catch (error) {
      // The next answer of `sync` carries the reason to the screens, which show it over the chats that the phone kept.
      settle(failed(error));
      return '';
    }
  },

  // The socket of a round. It opens synchronously, with the ticket that `prepare` kept, and queues what comes.
  socket: ([key]) => {
    const entry = tickets.get(key);
    tickets.delete(key);
    if (!entry) throw new Error('Connect again.');
    if (conn) end(conn, 'A new connection replaced this one.');
    const c: Conn = { key, socket: null, open: false, ended: '', queue: [], waiters: [], n: 0 };
    conn = c;
    plan = entry.plan;
    tunnel = null;
    tunnelKey = '';
    // A socket that hears nothing for 90 seconds ends (`exactIdleTimeout`): one that never opened, or one that died
    // with no close event while the phone slept or lost its network, gave no task a reason to connect again.
    return fetch(`wss://coconut-push.gumroad.workers.dev/v1/tunnels/${entry.plan.route}/client?ticket=${entry.ticket}`, {
      exactIdleTimeout: 2 * LONG_POLL,
      exactStream(event: StreamEvent, socket?: StreamSocket): Sock {
        if (socket) c.socket = socket;
        if (event.type === 'open') {
          c.open = true;
        } else if (event.type === 'message') {
          if (typeof event.data === 'string') {
            // The relay's own words: an error before it closes the socket, or a pong.
            try {
              const said = JSON.parse(event.data) as { type?: string; code?: string };
              if (said.type === 'error') end(c, RELAY_ERRORS[said.code ?? ''] ?? 'The connection to your Mac ended.');
            } catch {
              // A pong.
            }
          } else {
            const bytes = new Uint8Array(event.data);
            const waiter = c.waiters.shift();
            if (waiter) waiter.resolve(bytes);
            else c.queue.push(bytes);
          }
        } else if (event.type === 'close' || event.type === 'error') {
          end(c, c.open ? LOST : REFUSED);
          // No read waits on a socket that never opened, so the screens learn why from here.
          if (!c.open && conn === c) settle(REFUSED);
        }
        c.n += 1;
        return { key, status: c.ended !== '' ? 'closed' : c.open ? 'open' : 'connecting', n: c.n };
      },
    });
  },

  // Asked for each event of the socket, so an answer that waits for the socket goes on (see the top of the module).
  deliver: ([n]) => n,

  // The handshake of a round, then its work: a pairing pairs and keeps the keys; a session with the Mac reads its state.
  sync: async ([key, open], store, storage) => {
    await openKept(store, storage);
    const paired = loadPairing(store);
    if (!open || !conn || conn.key !== key || !plan) return status(key);
    try {
      if (!tunnel || tunnelKey !== key || tunnel.session.broken) {
        tunnel = null;
        const c = conn;
        const made = await connect(linkOf(c), plan.keys, plan.macKey, plan.psk);
        // A socket of a newer round took the place of this one meanwhile.
        if (conn !== c) throw new Error('A new connection replaced this one.');
        tunnel = made;
        tunnelKey = key;
      }
      // The tunnel of this round, also when a newer round replaces the module's meanwhile.
      const mac = tunnel;
      if (plan.kind === 'pair') {
        if (!setup) throw new Error('This code no longer works.');
        const reply = await mac.request('POST', '/v1/pair', { Accept: 'application/json', 'Content-Type': 'application/json', 'Idempotency-Key': crypto.randomUUID() },
          utf8(JSON.stringify({ code: setup.code, device_name: 'Coconut on Exact' })));
        if (reply.status !== 200) throw new Error(reply.status === 401 ? 'This code no longer works.' : failureOf(reply));
        const made = JSON.parse(text(reply.body)) as { token: string; device_id: string };
        const kept: Pairing = {
          route: plan.route, macKey: toBase64Url(plan.macKey), macName: setup.name, deviceId: made.device_id, token: made.token,
          client: clientToken(mac.session.handshakeHash), privateKey: toBase64Url(plan.keys.privateKey), publicKey: toBase64Url(plan.keys.publicKey),
        };
        store.set(SAVED, JSON.stringify(kept));
        pairing = kept;
        setup = null;
        box = null;
        pairKeys = null;
        pairs += 1;
        lastError = '';
        return status();
      }
      // The first read of the Mac is its whole state. Each read after it asks for what changed after the cursor of the
      // last one (`updates`) and merges it, also on a new socket. In a round it waits up to 20 seconds on the Mac for a
      // change, so the next read starts as soon as it ends; the first read of a round waits for nothing, so a round
      // that follows a failure clears it at once.
      const decoded = async (reply: Reply): Promise<unknown> => {
        if (reply.status === 401) {
          forget(store, storage);
          throw new Error('This phone is no longer paired with your Mac.');
        }
        if (reply.status !== 200) throw new Error(failureOf(reply));
        return jsonOf(reply);
      };
      const read = { 'Accept-Encoding': 'gzip', 'X-Coconut-State': 'recent', 'X-Coconut-Work': 'recent', 'X-Coconut-Updates': '4' };
      const base = latest;
      const started = pairing;
      let next: Snapshot | null;
      let page: Page | null = null;
      if (!base) {
        next = (await decoded(await mac.request('GET', '/v1/state', headers('GET', read)))) as Snapshot;
      } else {
        const wait = polled === key ? 20 : 0;
        // The open chat: the Mac holds the notification of a message that it shows (team_phone_push.py).
        const view = viewing ? `&viewing=${encodeURIComponent(viewing)}` : '';
        page = (await decoded(await mac.request('GET', `/v1/updates?after=${base.cursor}&wait=${wait}${view}`, headers('GET', read), undefined, LONG_POLL))) as Page;
        // A page that does not follow the state drops it, and the next read takes the whole state again.
        next = latest === base ? applying(page, base) : null;
      }
      // A `forget` during the read made the answer one of another pairing: it is dropped.
      if (pairing !== started) return status(key);
      latest = next;
      if (next && (!page || page.reset || page.issues)) issuesRead(next);
      if (!base && next) takeSpaceName(next);
      polled = key;
      if (next && page?.documents_changed) pagesChanged += 1;
      const spacesChanged = !spacesRead || !page || !!page.reset || !!page.team_changed || (page.team_messages_changed ?? []).length > 0
        || (page.team_directs_changed ?? []).length > 0 || (page.team_bot_directs_changed ?? []).length > 0
        || (page.team_typing_changed ?? []).length > 0;
      // The models of the Mac come with the first state, again when they changed, and at most once a minute. The read
      // runs with the read of the spaces: neither one needs the other.
      const at = next ? parse(next.server_time) : settingsAt;
      const settingsRead = next && (!settingsGot || page?.settings_changed || page?.reset || at - settingsAt >= MINUTE) ? readSettings(mac, at) : undefined;
      if (next && spacesChanged) await readSpaces(mac).catch(() => undefined);
      if (next && (!page || page.reset || page.cursor !== page.after || spacesChanged)) {
        liveState = fromSnapshot(next);
        cached = false;
        unsaved = true;
        version += 1;
      }
      // The phone keeps the state at most every 10 seconds of the Mac's clock while changes stream, and what is left once
      // a read brings no change.
      if (next && paired && unsaved && (at - cachedAt >= CACHE_EVERY || (page !== null && page.cursor === page.after))) {
        unsaved = false;
        cachedAt = at;
        await saveCache(storage, paired.route, { ...next, titles: Object.fromEntries(openedTitle), spaces: liveSpaces, device: paired.deviceId });
      }
      await settingsRead;
      reads += 1;
      settle('');
      return status(key);
    } catch (error) {
      // A socket that ended after its round read the Mac is no fault: iOS ends it while the app is in the background,
      // and the network or the relay can end it at any time. The next round connects at once (`retryingNow`), and the
      // screens keep what they show with no banner. A pairing that the Mac revoked still says so.
      const c = conn;
      // A round that a newer one replaced (`wake`) says nothing: the newer round tells.
      if (c !== null && c.key !== key) return status(key);
      settle(failed(error), polled === key && c !== null && c.key === key && c.ended !== '' && c.ended !== RELAY_ERRORS.revoked);
      return status(key);
    }
  },

  loadHome: ([live, _version, chosenMain, zero]): Home => {
    useLive = live;
    launchAt = zero;
    const s = ensure();
    const at = zeroOf(s, zero);
    // A state from the cache says so until the Mac answers. A quiet error shows nothing while the next round connects.
    const banner = !live ? '' : lastError !== '' && !quiet ? lastError : liveState && !cached ? '' : `Connecting to ${pairing?.macName ?? 'your Mac'}…`;
    // The agents of the person, the main agent first: the pencil of Chats starts a chat with one of them.
    // The person can choose another main agent on this phone (You); else it is the one that the Mac marks.
    const mainId = s.agents.some((p) => p.id === chosenMain) ? chosenMain : s.mainId;
    const coconut = (p: Agent): number => Number(s.chats.get(p.id)?.coconut === true);
    const agents = ordered(s).sort((a, b) => coconut(b) - coconut(a) || Number(b.id === mainId) - Number(a.id === mainId));
    // The space agents, each by its original chat (also before its first message): in the pencil's menu a tap
    // starts a new chat with it. A space has no chat of people.
    const spaceAgents = Array.from(s.chats.values()).filter((c) => c.kind === 'direct' && !isAgentThread(c))
      .map((c): Agent => ({ id: c.id, name: c.agentName }));
    const main = agents.find((p) => p.id === mainId);
    return {
      agents,
      // Without the Coconut agent, `main` is empty.
      main: main ?? none,
      spaceAgents,
      // The bar of the one bar writes to the first space agent: the files that one message to it takes.
      spaceFiles: spaceAgents.length > 0 ? fileLimit(spaceAgents[0].id, 'direct', live) : 0,
      spaceName: live ? macSpace : s.spaceName,
      mac: live ? pairing?.macName ?? 'your Mac' : '',
      // A space has no main agent to choose (`main_agent` of `has` is false): only the demo shows the choice.
      mainAgent: !live,
      connected: live && liveState !== undefined && lastError === '',
      // The Coconut chat is always the first row; then the newest (the owner, 2026-11-30: Chats).
      // A direct chat shows once it holds talk: a blocker ask or its tap answer makes no row.
      chats: Array.from(s.chats.values()).filter((c) => !c.archived && (c.kind !== 'direct' || c.messages.some((m) => !m.quiet))).map((c) => rowOf(s, c, at))
        .sort((a, b) => Number(b.id === s.mainId) - Number(a.id === s.mainId)
          || b.at - a.at || (a.id < b.id ? -1 : 1)),
      // A blocker chat closes itself, so it is no chat that the person deleted: search finds it, and a new message
      // brings it back.
      deleted: Array.from(s.chats.values()).filter((c) => c.archived && blockerTitleOf(c) === '').map((c) => rowOf(s, c, at)).sort((a, b) => b.at - a.at),
      live,
      banner,
    };
  },

  // The messages that have the words of the bar (findMessages).
  findMessages: ([query, words, live, _version, zero]): Promise<Found> => {
    useLive = live;
    launchAt = zero;
    const s = ensure();
    return findMessages(s, zeroOf(s, zero), query, words);
  },

  // Every page of the Library for All pages (LibraryView), in the order of the Library: pinned first, then the newest.
  // `GET /v1/documents` is older than the pages, so a Mac that cannot open a page still lists it.
  // Before the Mac's connection is ready, it waits for it as a write does.
  loadPages: async ([live, opens, pairs, zero]): Promise<PageList> => {
    useLive = live;
    const s = ensure();
    if (!live) return { pages: demoPages.map((d) => foundPage(s, d, parse(d.updated_at) + zero - parse(fx.server_time))), error: '', loaded: true, pairs };
    for (let waited = 0; opens !== pageListOpens && !connected(); waited += CONNECT_LOOK) {
      if (waited >= CONNECT_WAIT) return { pages: [], error: lastError || 'Your Mac is not connected.', loaded: true, pairs };
      await new Promise<void>((resolve) => setTimeout(resolve, CONNECT_LOOK));
    }
    const error = await pageListFor(opens);
    return { pages: error ? [] : pageList.map((d) => foundPage(s, d, parse(d.updated_at))), error, loaded: true, pairs };
  },

  // A message of the open page's web view (`message=` of its iframe): what it asks, or nothing.
  readPageAsk: ([data, pageId]): PageAsk => pageAskOf(data, pageId),

  // What a link of the app on a page asks, once the Undo of its line passed (`appLink`): words for an agent, with the
  // page as context, or the answer of a blocker as a tap gives it. An agent of this Mac gets the words in its
  // chat through Ask Coconut's path, with the line that names the page. A space agent gets them in its direct
  // chat with the person, with the page (`about_document_id`) when it wrote that page.
  actOnPage: async ([url, pageId], store, storage, native): Promise<{ ok: boolean; error: string }> => {
    const ask = appLink(url, pageId);
    const s = ensure();
    const found = APP_LINK.exec(url) as RegExpExecArray;
    const query = new URLSearchParams(found[3] ?? '');
    try {
      if (ask.type === 'ask') {
        const page = pageOf(pageId);
        const target = decodeURIComponent(found[2] ?? '');
        const agent = (target ? agentOf(s, target) : page ? writerOf(s, page) : null) as { id: string; name: string; space: string };
        const words = (query.get('text') ?? '').trim();
        if (agent.space) {
          const direct = directWith(s, agent);
          if (!useLive) {
            // The demo's space agent gets the words in its one-to-one chat, as a send there.
            const chat = s.chats.get(direct);
            if (chat) {
              const at = newest(chat) + SECOND - (s.zero === null ? 0 : launchAt - s.zero);
              if ((await sources.queueMessage([direct, words, [], [], at, ''], store, storage, native)).id !== '') await sources.sendMessage([direct], store, storage, native);
            }
            return { ok: true, error: '' };
          }
          const about = page && page.bot_id === agent.id ? { about_document_id: page.id } : {};
          await write('POST', `/v1/team/rooms/${encodeURIComponent(agent.space)}/directs/${encodeURIComponent(agent.id)}/messages`, { text: words, ...about });
          // The send names no thread, so the Mac's answer names none: a read of the spaces brings the message into the
          // chat of the thread that the Mac chose (a page's message goes to the thread of that page).
          await readSpaces(tunnel as Tunnel).catch(() => undefined);
          if (latest) liveState = fromSnapshot(latest);
          version += 1;
          return { ok: true, error: '' };
        }
        // The words go to the agent's chat, with one line for the agent about the page (`aboutLine`), after
        // its newest row, in the times of the launch.
        const writer = page ? writerOf(s, page) : null;
        const said = page ? `${words}\n\n${aboutLine('page', page.title, page.key ?? '', writer?.name ?? '')}` : words;
        const main = s.chats.get(agent.id);
        const last = main ? newest(main) : Number.NaN;
        const at = (Number.isFinite(last) ? last : 0) + SECOND - (s.zero === null ? 0 : launchAt - s.zero);
        const sent = !!main && (await sources.queueMessage([agent.id, said, [], [], at, ''], store, storage, native)).id !== ''
          && (await sources.sendMessage([agent.id], store, storage, native)).ok;
        return sent ? { ok: true, error: '' } : { ok: false, error: `Not sent to ${agent.name}. Open the chat to try again.` };
      }
      if (ask.type === 'blocker') {
        const ref = decodeURIComponent(found[2] ?? '');
        const where = blockerIn(s, ref);
        const choice = (query.get('answer') ?? '').trim().toLowerCase();
        const option = where?.blocker.options.find((o) => o.id.toLowerCase() === choice || o.label.toLowerCase() === choice);
        // A link shows no task: only a tap on the blocker that shows it gives it to the agent.
        if (option?.task) return { ok: false, error: 'Open the card to approve this task.' };
        const pick = where && option ? await sources.chooseOption([where.chat.id, ref, option.id, where.blocker.revision], store, storage, native) : { id: '' };
        if (pick.id === '') return { ok: useLive ? false : true, error: useLive ? 'This to-do no longer takes that answer.' : '' };
        const sent = await sources.answerBlocker([where?.chat.id ?? '', pick.id], store, storage, native);
        return { ok: sent.ok, error: sent.ok ? '' : failures.get(ref) ?? 'The answer did not go. Open the to-do to try again.' };
      }
      return { ok: false, error: NOT_KNOWN };
    } catch (error) {
      return { ok: false, error: (error as Error).message || 'Your Mac did not take it.' };
    }
  },

  // A file of a chat with a space agent, full screen: the phone reads it from the Mac once, keeps it with the extension
  // of its name, so the web view knows its type, and shows it with no scripts. A PDF or a picture shows as itself, and
  // every other file as its text: an HTML file can load from the web, and opening it must tell no server.
  openFile: async ([id, live], _store, storage): Promise<PageFile> => {
    useLive = live;
    const file = directFiles.get(id);
    if (!live || !file) return pageFailed(id, file?.name ?? '', 'This file is not on this phone.');
    // The name starts with the count of pairings, so a copy of an earlier pairing is never read. A file that the phone
    // keeps opens with no connection; only a file that it does not keep needs the Mac.
    const ext = /\.[A-Za-z0-9]{1,8}$/.exec(file.name)?.[0].toLowerCase() ?? '';
    const path = `${FILES}/${pairs}-${id.replace(/[^A-Za-z0-9-]/g, '')}${/^\.(pdf|png|jpe?g|gif|heic|webp)$/.test(ext) ? ext : '.txt'}`;
    try {
      if (!(await storage.fs.stat(path).then(() => true, () => false))) {
        if (!connected()) return pageFailed(id, file.name, lastError || 'Your Mac is not connected.');
        const reply = await (tunnel as Tunnel).request('GET', file.path, headers('GET'));
        if (reply.status !== 200) return pageFailed(id, file.name, failureOf(reply));
        await makeFolder(storage, UPLOADS);
        await makeFolder(storage, FILES);
        await storage.fs.atomicWriteFile(path, reply.body);
      }
      return { id, key: '', title: file.name, path, error: '', old: false, gone: false };
    } catch (error) {
      return pageFailed(id, file.name, (error as Error).message || 'The file did not open.');
    }
  },

  // A page as one HTML file (DocumentPage): the demo's from the app's assets, the Mac's from GET /v1/documents/<id>/page
  // into the phone's scratch folder, once for each version. A Mac without that route is older than this app.
  openPage: async ([id, live, _round, _changed], _store, storage): Promise<PageFile> => {
    useLive = live;
    if (!live) {
      const page = demoPages.find((d) => d.id === id);
      return page ? { id, key: '', title: page.title, path: `assets/demo/pages/${id}.html`, error: '', old: false, gone: false } : pageFailed(id, '', 'This page is not in the demo.');
    }
    if (!connected()) return pageFailed(id, '', lastError || 'Your Mac is not connected.');
    if (pageGate.id === id) await pageGate.open;
    pageGate = { id, open: new Promise<void>((resolve) => setTimeout(resolve, PAGE_EVERY)) };
    let title = '';
    try {
      let page = (await readPageList()).find((d) => d.id === id);
      // A key that a link names and the Library does not list: the Mac finds the page (GET /v1/documents/<key>).
      if (!page && /^[a-z0-9][a-z0-9-]{0,63}$/.test(id)) {
        const found = await (tunnel as Tunnel).request('GET', `/v1/documents/${id}`, headers('GET', { 'Accept-Encoding': 'gzip' }));
        if (found.status === 200) keyedPages.set(id, page = (await jsonOf(found)) as LvDocument);
        else if (found.status !== 404) return pageFailed(id, '', failureOf(found));
      }
      if (!page) return pageFailed(id, '', 'This page is no longer in the Library.', false, true);
      title = page.title;
      const path = `${PAGES}/${id}-${page.version}-a3${kitOfMac ? `-${kitOfMac}` : ''}.html`;
      const kept = await storage.fs.stat(path).then(() => true, () => false);
      if (!kept) {
        const reply = await (tunnel as Tunnel).request('GET', `/v1/documents/${encodeURIComponent(id)}/page`, headers('GET', { 'Accept-Encoding': 'gzip' }));
        if (reply.status !== 200) {
          const why = failureOf(reply);
          return pageFailed(id, title, why, reply.status === 404 && why === 'This route was not found.');
        }
        const gzipped = Object.entries(reply.headers).some(([name, value]) => name.toLowerCase() === 'content-encoding' && value.toLowerCase() === 'gzip');
        await makeFolder(storage, UPLOADS);
        await makeFolder(storage, PAGES);
        await storage.fs.atomicWriteFile(path, gzipped ? await gunzip(reply.body) : reply.body);
        await tidyPages(storage, id, path);
      }
      return { id, key: page.key ?? '', title, path, error: '', old: false, gone: false };
    } catch (error) {
      return pageFailed(id, title, (error as Error).message || 'The page did not open.');
    }
  },

  // The actions of a page (LibraryDocumentView's menu): Pin and Unpin (PATCH /v1/documents/<id> with `pinned`, a key in
  // `pins` of the member's layout file). The demo also deletes a page and shares it with its space; a page of a space
  // offers neither (`fromSpace`, no `shares`). Each change shows at once in every list of pages; a refusal puts the page
  // back and says why, in the Mac's words, on the page.
  changePage: ([op, id, space, on]) => {
    const edit = op === 'pin' ? (d: LvDocument): LvDocument | null => ({ ...d, pinned: on })
      : op === 'delete' ? (): LvDocument | null => null
      : op === 'share' ? (d: LvDocument): LvDocument | null => {
        const name = spacesNow().find((r) => r.room === space)?.name ?? space;
        const others = (d.teams ?? []).filter((t) => t.room !== space);
        return { ...d, teams: on ? [...others, { room: space, name }] : others };
      }
      : null;
    if (!edit) return refused('');
    if (!useLive) {
      demoPages = demoPages.flatMap((d) => (d.id !== id ? [d] : [edit(d)].filter((x): x is LvDocument => x !== null)));
      return done;
    }
    if (op !== 'pin') return refused('');
    // Each request owns its edit, in the order of the taps: a refusal takes back only its own.
    pageEditCount += 1;
    const key = `page-${pageEditCount}`;
    const entry = { id, edit, read: Infinity };
    pageEdits.set(key, entry);
    withEdits();
    return later('page', async () => {
      try {
        await write('PATCH', `/v1/documents/${encodeURIComponent(id)}`, { pinned: on });
        // The next read of the list that starts now has the change, and takes the edit off.
        entry.read = listReads;
        pageListOpens = -1;
        return '';
      } catch (error) {
        pageEdits.delete(key);
        withEdits();
        return (error as Error).message || 'Your Mac did not change the page.';
      }
    });
  },

  // The words of a page for the system share sheet (GET /v1/documents/<id>).
  // The demo shares the title and the summary.
  pageWords: async ([id]): Promise<{ id: string; title: string; text: string; error: string }> => {
    if (!useLive) {
      const page = demoPages.find((d) => d.id === id);
      if (!page) return { id, title: '', text: '', error: 'This page is not in the demo.' };
      return { id, title: page.title, text: [page.title, page.summary ?? ''].filter((t) => t !== '').join('\n\n'), error: '' };
    }
    try {
      const reply = await (tunnel as Tunnel).request('GET', `/v1/documents/${encodeURIComponent(id)}`, headers('GET', { 'Accept-Encoding': 'gzip' }));
      if (reply.status !== 200) return { id, title: '', text: '', error: failureOf(reply) };
      const pageJson = (await jsonOf(reply)) as { title?: string; content?: string };
      return { id, title: pageJson.title ?? '', text: pageJson.content ?? '', error: '' };
    } catch (error) {
      return { id, title: '', text: '', error: (error as Error).message || 'The page did not load.' };
    }
  },

  // A reaction on a message, or its removal. A chat with a space agent sends it (reactInDirect); a chat of the demo's
  // agents keeps it in memory. A space has no chat of an agent of this Mac (`bots` of GET /v1/state is empty).
  reactMessage: ([chatId, id, emoji, on]) => {
    const chat = ensure().chats.get(chatId);
    const m = chat?.messages.find((x) => x.id === id);
    if (chat && m && chat.kind !== 'agent') return reactInDirect(chat, m, emoji, on);
    if (!REACTIONS.includes(emoji) || useLive) return done;
    const x = ensure().chats.get(chatId)?.messages.find((y) => y.id === id);
    if (x && x.reactions.includes(emoji) !== on) x.reactions = on ? [...x.reactions, emoji] : x.reactions.filter((e) => e !== emoji);
    return done;
  },

  loadChat: ([zero, id, live, _version, offset, opened, _media]): Chat => {
    useLive = live;
    launchAt = zero;
    const s = ensure();
    const chat = s.chats.get(id);
    if (!chat) return emptyChat;
    markOf(chat, opened);
    const at = zeroOf(s, zero);
    const agent = chat.kind === 'agent';
    // The day of a time in the zone of the person: a row of a new day shows the day above it (DaySeparatorRow).
    const dayOf = (ms: number): number => Math.floor((ms + offset * MINUTE) / DAY);
    const mark = newLines.get(chat.id) ?? '';
    // The messages that a task holds for its next turn, and the ones of them that the person can still edit or delete.
    const held = new Set(chat.queue.map((h) => h.id));
    const editable = new Set(chat.queue.filter(changes).map((h) => h.id));
    const lines: Message[] = [];
    let missing = 0;
    let lastDay = Number.NaN;
    let read = false;
    let previous: Msg | null = null;
    for (const m of chat.messages) {
      const time = at + m.at;
      const day = dayOf(time);
      const photos = m.photos.map(photoOf);
      const blocker = m.blocker ? [blockerView(m.blocker, chat.kind === 'direct', chatsOf(s, m.blocker.ref, m.blocker.title, at))] : [];
      missing += photos.filter((p) => p.state === 'loading').length + blocker.reduce((n, c) => n + c.previews.filter((p) => p.state === 'loading').length, 0);
      // Photos that one agent sent one after another on one day are one row (TranscriptEntry.grouped).
      const last = lines[lines.length - 1];
      if (m.kind === 'photos' && previous?.kind === 'photos' && previous.from === m.from && last && dayOf(last.at) === day && time - (at + previous.at) < 15 * MINUTE) {
        lines[lines.length - 1] = { ...last, photos: [...last.photos, ...photos] };
      } else {
        // As Messages: a time in the middle above a row of a new day or after a quiet hour, and rows of one side
        // close together until the other side speaks, a blocker or a notice comes, or a time shows.
        const stamped = day !== lastDay || !previous || time - (at + previous.at) > HOUR;
        const plain = (k: string): boolean => k === 'text' || k === 'photos' || k === 'activity';
        const follows = !stamped && !!last && last.mine === m.mine && plain(last.kind) && plain(m.kind);
        lines.push({
          id: m.id, kind: m.kind, mine: m.mine, author: m.author, at: time, title: m.title, body: m.body, detail: m.detail,
          failed: m.failed, startsDay: day !== lastDay, stamped, follows, tail: true, newLine: read && !m.mine,
          sender: m.sender, quote: m.quote, quoteAuthor: m.quoteAuthor, photos, blocker,
          receipt: '', held: editable.has(m.id), reactions: m.reactions, chosen: m.chosen ?? m.reactions,
          // A saved text, whole (not still streaming): in a chat with a space agent one that the Mac has (`entry`), or one of
          // the demo.
          react: m.kind === 'text' && !m.failed && !m.streaming && !m.fixed && !m.id.startsWith('out-') && (agent ? !editable.has(m.id) : !m.quiet && (!useLive || !!m.entry)),
          paras: m.kind === 'text' ? parasOf(m.body) : [],
          bubbles: m.kind !== 'text' ? [] : m.mine ? [{ key: '0', paras: parasOf(m.body) }] : bubblesOf(parasOf(m.body)),
        });
        // The person's own rows never take the line, and the person's words read the chat: no later row takes it.
        if (!m.mine || m.reads) read = false;
      }
      // The New line goes above the first row of an agent after the message that the person read last
      // (UnreadMark.firstNewRow).
      if (m.id === mark) read = true;
      lastDay = day;
      previous = m;
    }
    // A row that the next row follows has no small corner: only the last bubble of a group has it.
    for (let i = 0; i + 1 < lines.length; i++) if (lines[i + 1].follows) lines[i] = { ...lines[i], tail: false };
    // Under the newest message of the person, as Messages: Sending… while it goes, Not Delivered when it failed, else
    // Delivered (a chat with a space agent, or the demo); in an agent's chat the rule below says Read or Delivered.
    const newestMine = lines.map((l) => l.mine && (l.kind === 'text' || l.kind === 'photos')).lastIndexOf(true);
    if (newestMine >= 0) {
      const sends = outgoing.get(chat.id) ?? [];
      const send = sends.find((o) => o.rows.some((r) => r.id === lines[newestMine].id));
      const state = send?.failed ? 'Not Delivered' : send && !send.went ? 'Sending…' : !agent || !useLive ? 'Delivered' : '';
      lines[newestMine] = { ...lines[newestMine], receipt: state };
    }
    // Under the last message of the person that a task held, as Messages: Read once an agent row came after it, else
    // Delivered. A Stop cancels the task that held it, and the Mac's notice of the Stop is an agent row, but no turn
    // took the message: it stays Delivered.
    const lastMine = lines.map((l) => l.mine && l.kind === 'text').lastIndexOf(true);
    const holder = lastMine >= 0 ? everHeld.get(lines[lastMine].id) : undefined;
    if (holder !== undefined && lines[lastMine].receipt === '') {
      const stopped = !taken.has(lines[lastMine].id) && ['cancelled', 'failed'].includes((latest?.tasks ?? []).find((t) => t.id === holder)?.status ?? '');
      const answered = !stopped && lines.slice(lastMine + 1).some((l) => !l.mine);
      lines[lastMine] = { ...lines[lastMine], receipt: answered ? 'Read' : 'Delivered' };
    }
    // The working line is the last row of a chat whose agent works.
    if (chat.run) lines.push({ ...rowDefaults, id: 'working', kind: 'status' });
    const turn: Turn = chat.run
      ? {
        running: true, startedAt: at + (chat.run.turnAt ?? chat.run.startedAt), stepAt: at + chat.run.startedAt, phase: chat.run.phase,
        writing: chat.run.phase === PHASES.writing, detail: chat.run.detail, model: modelOfChat(),
      }
      : idle;
    return {
      id: chat.id, kind: chat.kind, title: chat.label, agent: chat.agentName,
      messages: lines, turn, toolbar: agent, live, missing, muted: chat.muted === true,
      canDelete: chat.kind === 'agent' && chat.id === chat.agentId && !chat.coconut,
      canRename: chat.kind === 'agent' && chat.renamable === true,
      // The newest blocker of this chat that waits for the person, which "Waiting for you" brings into view.
      waiting: [...lines].reverse().find((l) => l.kind === 'blocker' && l.blocker.some((c) => c.pending && !c.waiting && !c.sending))?.id ?? '',
      // The newest message that came from another side and is whole: when it changes in the open chat, the phone taps.
      heard: heardOf(chat.messages)?.id ?? '', heardAt: heardOf(chat.messages)?.at ?? 0,
      readTo: replyRead(chat),
      files: fileLimit(chat.id, chat.kind, live),
    };
  },

  // The photos of the open chat that the phone has yet to keep, one from the Mac in each answer, the newest first, as
  // the chat opens at its newest row. A copy that the phone kept on an earlier launch counts without a download. A file
  // that is no image the phone can read, or that the Mac does not send, shows that it did not load. The view asks again
  // while photos are missing and the Mac is connected.
  loadMedia: async ([id, live], _store, storage) => {
    useLive = live;
    const chat = ensure().chats.get(id);
    if (!chat || !useLive || !connected()) return { n: mediaCount, missing: 0 };
    await tidyPhotos(storage, chat);
    // With the files of the chat's rows, the previews of its blockers that wait, which Inbox shows also when the phone
    // does not hold their rows.
    const previews = [...blockerRows.values()].filter((d) => d.bot_id === id && d.status === 'pending').flatMap((d) => (d.previews ?? []).map((p) => p.artifact_id));
    const wanted = [...new Set([...filesOf(chat), ...previews])].filter((file) => !kept.has(file) && !unloadable.has(file));
    for (const file of wanted) {
      if (looked.has(file)) continue;
      looked.add(file);
      const tile = `${PHOTOS}/${file}-tile.jpg`;
      const full = `${PHOTOS}/${file}.jpg`;
      try {
        await storage.fs.stat(tile);
        await storage.fs.stat(full);
        kept.set(file, { tile, full });
      } catch {
        // Not kept yet.
      }
    }
    const next = wanted.find((file) => !kept.has(file));
    if (next) await fetchPhoto(storage, next);
    mediaCount += 1;
    return { n: mediaCount, missing: filesOf(chat).filter((file) => !kept.has(file) && !unloadable.has(file)).length };
  },

  // The pictures of a paste (`files` of its ClipboardEvent: `doc:` files, a copied picture as `image.png`), each copied
  // into PASTED as a picked photo, so the field shows it and Send fits it as it fits a photo of the library. Other
  // files stay out, and the names of the pictures that do not copy come back (`failed`). No draft, Send or row outlives
  // a launch, so no copy of an earlier launch is in use.
  pastePhotos: async ([paths, place], _store, storage): Promise<{ files: PickedFile[]; place: string; failed: string[] }> => {
    const files: PickedFile[] = [];
    const failed: string[] = [];
    await makeFolder(storage, UPLOADS).catch(() => undefined);
    if (!pasteSwept) for (const old of await storage.fs.readdir(PASTED).catch((): string[] => [])) await storage.fs.rm(`${PASTED}/${old}`).catch(() => undefined);
    pasteSwept = true;
    await makeFolder(storage, PASTED).catch(() => undefined);
    for (const from of paths.filter((p) => IMAGE_NAME.test(p))) {
      const name = from.split('/').pop() as string;
      const path = `${PASTED}/${crypto.randomUUID()}-${name}`;
      try {
        await storage.fs.copyFile(from, path);
        const ext = name.split('.').pop()?.toLowerCase();
        files.push({ path, name, type: `image/${ext === 'jpg' ? 'jpeg' : ext}`, size: (await storage.fs.stat(path)).size, width: null, height: null, duration: null });
      } catch {
        failed.push(name);
      }
    }
    return { files, place, failed };
  },

  // A tap on a photo that did not load: it counts as missing again, so the open chat asks the Mac for it once more.
  retryPhoto: ([key]) => {
    unloadable.delete(key.replace(/^file:/, ''));
    return { ok: true };
  },

  // Model and Effort in the + menu of a chat (ModelChoice): the models of the Mac by their names, without the provider,
  // and the efforts of the model that every chat runs with. Without a catalog of the Mac yet both are empty.
  modelOptions: ([live]) => {
    useLive = live;
    const catalog = catalogNow();
    if (!catalog) return { models: [], efforts: [] };
    const current = catalog.default;
    const entry = entryOf(catalog, current);
    const effort = current.reasoning_effort ?? entry?.default_reasoning_effort ?? '';
    return {
      models: catalog.models.map((m) => ({ value: keyOf(m), title: m.name, chosen: m.id === current.model && m.provider === current.provider })),
      efforts: (entry?.reasoning_efforts ?? []).map((e) => ({ value: e, title: effortName(e), chosen: e === effort })),
    };
  },

  // Opening a chat reads it: its unread count goes, and the notices of a space are seen. The New line keeps the read mark
  // that the chat opened with.
  // Delete of a chat, and its Undo or Restore. A chat with a space agent goes by the archive of its chat, on this Mac
  // only. The demo also deletes a chat or an agent of its own, in memory; it keeps the Coconut agent.
  // The row leaves Recent (or Deleted chats) at once, and comes back with the reason when the Mac refuses.
  archiveChat: ([id, on]) => {
    const s = ensure();
    const chat = s.chats.get(id);
    const thread = !!chat && hasThreads(chat);
    if (!chat || (!thread && (chat.kind !== 'agent' || chat.coconut))) return refused('bar');
    const key = showNow((st) => {
      const c = st.chats.get(id);
      if (!c || c.archived === on) return false;
      c.archived = on;
      // An agent that goes leaves the pencil's menu until the next state of the Mac; one that comes back returns to it.
      if (c.id === c.agentId) st.agents = [...st.agents.filter((p) => p.id !== id), ...(on ? [] : [{ id, name: c.label }])];
      return true;
    });
    // A space has no chat of an agent of this Mac (`bots` of GET /v1/state is empty): only a thread goes to the Mac.
    if (!useLive || !thread) return done;
    return later('bar', async () => {
      const error = await archiveThread(chat, on);
      if (error === '') took(key);
      else putBack(key);
      return error;
    });
  },

  // A blocker chat closes itself (the owner, 2026-12-01): when the person leaves it and it waits for nothing
  // (`settled`), it is archived as a Delete archives it, and a new message in it shows it again (the Mac's list). The
  // Mac's list of the agent's chats is read once more first, so a message that came since the last read keeps
  // it open. Any other chat stays.
  closeBlockerChat: async ([id]): Promise<{ ok: boolean; error: string }> => {
    const s = ensure();
    const chat = s.chats.get(id);
    // A chat of the cache, or one while the spaces are read, has no typing sign that the phone can trust: it stays.
    if (!chat || chat.archived || blockerTitleOf(chat) === '' || !settled(s, chat) || (useLive && !spacesRead)) return { ok: false, error: '' };
    const direct = useLive ? directOf(id) : undefined;
    const archive = async (on: boolean): Promise<{ ok: boolean; error: string }> => {
      const error = await archiveThread(chat, on);
      return { ok: error === '', error };
    };
    if (!direct) return archive(true);
    const base = `/v1/team/rooms/${encodeURIComponent(direct.space)}/directs/${encodeURIComponent(direct.other)}`;
    // The `first` of the newest message of the chat, also an ask or an answer of a blocker.
    const newestNow = async (): Promise<number> => (((await jsonOf(await (tunnel as Tunnel).request('GET', `${base}/messages?limit=1&thread=${encodeURIComponent(direct.thread)}`, headers('GET')))) as { messages?: LvDirectMessage[] }).messages ?? [])
      .reduce((most, m) => Math.max(most, m.first), 0);
    let checked = 0;
    try {
      const listed = (await jsonOf(await (tunnel as Tunnel).request('GET', `${base}/threads`, headers('GET')))) as { threads?: Array<LvThread & { last_message?: { this_mac: boolean } }> };
      const t = (listed.threads ?? []).find((x) => x.id === direct.thread);
      // A chat that the Mac marks as not a blocker (`card: false`) stays in Recent, and so does one whose agent works.
      if (!t || t.card === false || t.unread !== 0 || (t.typing ?? 0) > 0 || t.last_message?.this_mac !== false) return { ok: false, error: '' };
      checked = await newestNow();
    } catch {
      return { ok: false, error: '' };
    }
    const closed = await archive(true);
    // A message that came between the check and the archive: the archive would hide it, so the chat shows again.
    if (closed.ok && (await newestNow().catch(() => -1)) !== checked) return archive(false);
    return closed;
  },

  // Rename of an agent of the demo or of a further chat of one ("..." of its chat): the new name shows at once
  // everywhere (`nameChat`). A space has no such chat, so `renameChat` sends nothing.
  nameChat: async ([id, name]): Promise<{ ok: boolean; error: string }> => {
    const s = ensure();
    const chat = s.chats.get(id);
    const to = name.trim().replace(/\s+/g, ' ');
    if (!chat || chat.kind !== 'agent' || chat.renamable !== true || to === '' || to === chat.label) return { ok: false, error: '' };
    relabel(s, chat, to);
    return { ok: true, error: '' };
  },
  renameChat: async (): Promise<{ ok: boolean; error: string }> => ({ ok: true, error: '' }),

  // The unread mark of the chat goes at once from Home and Recent; one that the Mac did not take comes back.
  markRead: ([id, opened, upTo]) => {
    const s = ensure();
    const chat = s.chats.get(id);
    if (!chat) return done;
    markOf(chat, opened);
    // A photo that did not load gets another try.
    unloadable.clear();
    // The read position is the newest message that the person saw now: a message that comes while the write waits stays
    // unread, so the mark hides only while the chat holds no newer message.
    const direct = useLive ? directOf(id) : undefined;
    // An automatic read names the position that the chat showed (`upTo`); an opening reads up to the newest message.
    const newest = direct ? (upTo > 0 ? upTo : direct.messages.reduce((most, m) => Math.max(most, m.first), 0)) : 0;
    const newer = (): boolean => !!directOf(id)?.messages.some((m) => m.first > newest);
    // A space has only chats with its agents (`bots` of GET /v1/state is empty), so only such a chat reads on the Mac.
    if (useLive && !direct) return done;
    const key = showNow((st) => {
      const c = st.chats.get(id);
      if (!c || c.unread === 0 || (useLive && newer())) return false;
      c.unread = 0;
      return true;
    });
    if (!direct) return done;
    return later('', async () => {
      try {
        const read = newest > 0 ? (await write('POST', `/v1/team/rooms/${encodeURIComponent(direct.space)}/directs/${encodeURIComponent(direct.other)}/read`, { first: newest, ...threadOf(direct) })) as { unread?: number } : {};
        // The Mac counts what stays unread after the position, and the mark shows that count.
        const now = directOf(id);
        if (now) now.unread = read.unread ?? 0;
        if (read.unread) {
          putBack(key);
          return '';
        }
        took(key);
        return '';
      } catch (error) {
        putBack(key);
        return failed(error);
      }
    });
  },

  // A message of the bar starts a new chat with the agent, titled by the first line of its words (a Photo, or the name of
  // the file, when it has files only), and its agent starts a turn. `title` and `key` name the page that the person
  // looked at, as one line after the words (`aboutLine`); a blocker's reply (`blocker`) starts as its answer.
  startChat: async ([agentId, said, at, blocker, files, photos, title, key], store, storage, native) => {
    const s = ensure();
    // Files with no words carry no page line: the Mac would take that line as the title of the chat.
    const words = title === '' || said === '' ? said : `${said}\n\n${aboutLine('page', title, key, '')}`;
    const heading = said.split('\n')[0].trim() || filesTitle(files);
    const agentMain = s.chats.get(agentId);
    if (agentMain && isAgentMain(agentMain)) return startThread(s, agentMain, words, at, blocker, store, storage, native, files, photos, heading);
    // Exactly the agent that the bar named at Send: one that is gone since then gets no words that were for another.
    // A space has no agent of this Mac (`bots` of GET /v1/state is empty): only the demo starts such a chat.
    const agent = s.agents.find((p) => p.id === agentId);
    if (!agent || useLive) return { id: '' };
    s.counter += 1;
    const id = `chat-${s.counter}`;
    const state = s;
    if (state.chats.has(id)) return { id };
    const firstAt = localAt(state, at);
    const shown = heading.length > 48 ? `${heading.slice(0, 47).trimEnd()}…` : heading;
    state.chats.set(id, {
      id, kind: 'agent', agentId: agent.id, agentName: agent.name, title: `${agent.name} · ${shown}`, label: shown,
      messages: [...(words === '' ? [] : [message(`${id}-1`, 'text', true, firstAt, words)]), ...fileRows(`${id}-f`, firstAt, files)],
      run: { startedAt: firstAt, phase: PHASES.thinking, detail: '' }, unread: 0, readMark: '', queue: [], coconut: false, renamable: true,
    });
    return { id };
  },

  // A message of a chat shows at once, with the files that were attached, and `sendMessage` then sends it: the words, a
  // row of the photos, which show from the phone's copies, and a row for each other file (in the demo their names close
  // the words as a line of code). A chat of the Mac keeps its rows in `outgoing` until the Mac's state has them.
  queueMessage: ([chatId, typed, files, photos, at, replyId]) => {
    const s = ensure();
    const chat = s.chats.get(chatId);
    if (!chat || (typed === '' && files.length === 0) || unsent.has(chatId)) return { id: '' };
    // A reply (a swipe on a message, or Reply in its menu) quotes the first line of the message, as the Mac's
    // `_reply_reference` does, and the Mac gets the message's ID (an agent's chat) or entry (a chat with a space agent).
    // An agent's chat takes only a text message as the target (service.py, _interaction_target): words about a blocker
    // (the page of a blocker) name it in the about line instead, which the bubble shows as "About: <title>".
    const target = replyId ? chat.messages.find((m) => m.id === replyId) : undefined;
    const to = target && (chat.kind !== 'agent' || target.kind === 'text') ? target : undefined;
    const blocker = to ? undefined : target?.blocker;
    const about = blocker ? `\n\n${aboutLine('blocker', blocker.title, '', chat.agentName)}` : '';
    const words = typed + about;
    const reply = !to ? '' : chat.kind === 'agent' ? to.id : to.entry ?? '';
    const quoted = !to ? {} : {
      quote: to.body.split('\n')[0], quoteAuthor: to.mine ? 'You' : to.author || (chat.kind === 'agent' ? chat.label : ''),
    };
    const pictures = files.filter((f) => f.type.toLowerCase().startsWith('image/') || IMAGE_NAME.test(f.name));
    const others = files.filter((f) => !pictures.includes(f));
    const photoRow = (id: string, time: number): Msg[] => (pictures.length === 0 ? [] : [message(id, 'photos', true, time, '', {
      photos: pictures.map((f) => ({ key: `url:${f.path}`, file: '', url: f.path, caption: '', width: f.width ?? 0, height: f.height ?? 0 })),
      from: 'user',
    })]);
    if (!useLive) {
      s.counter += 1;
      unsent.set(chatId, { words, files, photos, at, send: null, reply });
      // A message to an agent that works waits for its next turn, as a bubble with Delivered under it.
      if (chat.run && words !== '') {
        const id = `${chat.id}-q${s.counter}`;
        const task = chat.queue[0]?.task ?? `demo-task-${chat.id}`;
        chat.queue = [...chat.queue, { id, task, text: words, files: [], state: 'queued' }];
        everHeld.set(id, task);
        chat.messages = [...chat.messages, message(id, 'text', true, at, words, { reads: true, ...quoted })];
        return { id: chatId };
      }
      const names = others.map((f) => f.name).join(', ');
      const body = [words, names === '' ? '' : '`' + names + '`'].filter((part) => part !== '').join('\n\n');
      chat.messages = [...chat.messages, ...(body === '' ? [] : [message(`${chat.id}-m${s.counter}`, 'text', true, at, body, { reads: true, ...quoted })]), ...photoRow(`${chat.id}-p${s.counter}`, at)];
      return { id: chatId };
    }
    if (chat.kind === 'direct') {
      // A chat with a space agent takes files only when its Mac says so (`direct_files`).
      if (files.length > 0 && directOf(chatId)?.files !== true) return { id: '' };
      sends += 1;
      const rows = [...(words === '' ? [] : [message(`out-${sends}`, 'text', true, launchAt + at, words, quoted)]),
        ...photoRow(`out-${sends}-p`, launchAt + at),
        ...others.map((f, i) => message(`out-${sends}-${i}`, 'artifact', true, launchAt + at, bytesText(f.size), { title: f.name }))];
      chat.messages = [...chat.messages, ...rows];
      // Its rows stay in `outgoing` while it waits (so a rebuild keeps them), until a read holds it, or with the reason
      // when it fails; a new send drops the failed ones.
      const send: Outgoing = { id: `out-${sends}`, rows, text: words, files: files.length, before: new Set(), went: false, states: 0, failed: false };
      outgoing.set(chatId, [...accepted(chatId), send]);
      unsent.set(chatId, { words, files, photos, at, send, reply });
      return { id: chatId };
    }
    sends += 1;
    const n = sends;
    const sentAt = launchAt + at;
    const textOf = words || ATTACHMENT_ONLY;
    const send: Outgoing = {
      id: `out-${n}`,
      rows: [
        ...(words === '' ? [] : [message(`out-${n}`, 'text', true, sentAt, words, { reads: true, ...quoted })]),
        ...photoRow(`out-${n}-p`, sentAt),
        ...others.map((f, i) => message(`out-${n}-${i}`, 'artifact', true, sentAt, bytesText(f.size), { title: f.name })),
      ],
      text: textOf,
      files: files.length,
      before: new Set((latest?.messages ?? []).filter((m) => m.bot_id === chatId && m.role === 'user' && m.text.trim() === textOf).map((m) => m.id)),
      went: false, states: 0, failed: false,
    };
    unsent.set(chatId, { words, files, photos, at, send, reply });
    // The next send of a chat takes the place of a failure.
    outgoing.set(chatId, [...(outgoing.get(chatId) ?? []).filter((o) => !o.failed), send]);
    showOutgoing(chatId);
    return { id: chatId };
  },

  // The message that `queueMessage` showed goes. On the Mac its files go up first, and the message names them; files
  // alone go with ATTACHMENT_ONLY. A failure stays under the rows of the message. The agent of the chat starts a turn,
  // or, when one runs, the message waits for the next.
  sendMessage: async ([chatId], _store, storage) => {
    const send = unsent.get(chatId);
    unsent.delete(chatId);
    if (!send) return { ok: false };
    const direct = useLive ? directOf(chatId) : undefined;
    if (direct) {
      // A message to a space agent starts its turn on its Mac. Its files go up first, one upload each, when the Mac
      // takes them (`direct_files`), and the message names them.
      try {
        if (send.files.length > SPACE_FILES) throw new Error(`A message to this agent takes at most ${SPACE_FILES} files.`);
        const spaceBase = `/v1/team/rooms/${encodeURIComponent(direct.space)}`;
        const ids = await upload(storage, send.words, send.files, send.photos, spaceFile(spaceBase));
        const made = (await write('POST', `${spaceBase}/directs/${encodeURIComponent(direct.other)}/messages`, {
          text: send.words, ...threadOf(direct), ...(send.reply !== '' ? { reply_to: send.reply } : {}), ...(ids.length > 0 ? { files: ids } : {}),
        })) as { thread?: string; message?: LvDirectMessage };
        // The accepted message keeps its rows (`went`, with the Mac's ID) in the chat of its thread until a read of that
        // chat holds that ID.
        const where = made.thread ? threadChatId(direct.other, made.thread) : chatId;
        outgoing.set(chatId, (outgoing.get(chatId) ?? []).filter((o) => o !== send.send));
        if (send.send && made.message?.id) outgoing.set(where, [...accepted(where), { ...send.send, id: made.message.id, went: true }]);
        // The Mac answers the message as the chat of its thread shows it (tookMessage).
        await tookMessage(direct, made);
      } catch (error) {
        lastError = failed(error);
        if (send.send) outgoing.set(chatId, [...accepted(chatId), send.send]);
        notSent(chatId, send.send, send.at, error);
        return { ok: false };
      }
      if (latest) liveState = fromSnapshot(latest);
      version += 1;
      return { ok: true };
    }
    // A space has only chats with its agents (`bots` of GET /v1/state is empty): another chat is the demo's.
    if (useLive) return { ok: false };
    const s = ensure();
    const chat = s.chats.get(chatId);
    if (chat && chat.kind === 'agent' && !chat.run) chat.run = { startedAt: localAt(s, send.at), phase: PHASES.thinking, detail: '' };
    // The demo's space agent types at once (demoReply).
    if (chat && chat.kind === 'direct' && !useLive) chat.run = { startedAt: localAt(s, send.at), phase: PHASES.working, detail: '' };
    // A new message shows an archived chat with a space agent again, as the Mac's list does.
    if (chat && hasThreads(chat)) chat.archived = false;
    return { ok: true };
  },

  // Stop of a turn of the demo: the working line goes. A space has no task of this Mac to stop (`tasks` of GET
  // /v1/state is empty).
  stopTurn: ([chatId]) => {
    const chat = ensure().chats.get(chatId);
    if (!chat || useLive) return refused('');
    chat.run = null;
    return done;
  },

  // Edit and Delete of a message that a task of the demo holds for its next turn (the long press on its bubble). A
  // space has no such message (`tasks` of GET /v1/state is empty).
  editQueued: ([chatId, id, text]) => {
    const words = text.trim();
    const { chat, held } = queuedIn(chatId, id);
    if (!chat || !held || words === '' || !changes(held) || words === held.text) return done;
    const m = chat.messages.find((x) => x.id === id);
    if (!m || m.body === words) return done;
    chat.queue = chat.queue.map((h) => (h.id === id ? { ...h, text: words } : h));
    chat.messages = chat.messages.map((x) => (x.id === id ? { ...x, body: words } : x));
    return done;
  },

  // The message leaves the chat at once.
  removeQueued: ([chatId, id]) => {
    const { chat, held } = queuedIn(chatId, id);
    if (!chat || !held || !changes(held)) return done;
    chat.queue = chat.queue.filter((h) => h.id !== id);
    chat.messages = chat.messages.filter((m) => m.id !== id);
    return done;
  },

  // A choice on a blocker shows at once, with Undo, and `answerBlocker` sends it after the wait (AnswerUndoRow): the person
  // can take back a choice made by mistake, and nothing reaches the Mac before then. The reply names this one choice, so
  // a choice made again after an Undo goes once. The choice keeps the revision of the blocker as it showed (`seen`), as
  // the Decision of DecisionCard does, and the hashes of the draft and the previews of that revision: the Mac changes a
  // draft or previews only with a new revision, so a blocker of another revision has no hashes that the person saw, and
  // the Mac refuses its older revision (409). The demo holds its answer for Undo too, and refuses a blocker that changed.
  chooseOption: ([chatId, ref, optionId, seen]) => {
    const s = ensure();
    // Inbox shows a blocker of the Mac whose row the phone does not hold: its decision gives the blocker.
    const mac = useLive ? blockerRows.get(ref) : undefined;
    const found = blockerIn(s, ref) ?? (mac ? { chat: s.chats.get(chatId), blocker: blockerOf(mac, blockerRows), row: '' } : null);
    const option = found?.blocker.options.find((o) => o.id === optionId);
    if (!found || !found.chat || !option || found.chat.id !== chatId || answers.has(ref) || found.blocker.status !== 'pending') return { id: '' };
    failures.delete(ref);
    if (!useLive && found.blocker.revision !== seen) {
      failures.set(ref, 'This decision changed. Review it before answering.');
      return { id: '' };
    }
    choices += 1;
    const id = `${choices} ${ref}`;
    const same = found.blocker.revision === seen;
    const draftHash = same ? found.blocker.draftHash : '';
    const previewsHash = same ? found.blocker.previewsHash : '';
    // The hash of the task that the option showed: the Mac gives the agent only this text (team_asks.py).
    const taskHash = same ? option.taskHash ?? '' : '';
    // A blocker without options of its own takes an answer that names none.
    const named = !useLive || (blockerRows.get(ref)?.options.length ?? 0) > 0 ? option.id : null;
    answers.set(ref, { id, option: option.id, label: option.label, answer: option.answer, optionId: named, revision: seen, draftHash, previewsHash, taskHash, sending: false, undone: false });
    return { id };
  },

  // The app goes to the background: the answers that wait for their Undo go at once.
  hurryAnswers: () => {
    for (const holding of answers.values()) hurried.add(holding.id);
    return { ok: true };
  },

  // The app came back after a time away: a new round replaces the open socket of this round, and only while no write
  // waits for its answer. A round that still connects is left to finish.
  wakeRound: () => ({ ok: writing === 0 && conn !== null && conn.open && conn.ended === '' && conn.key === roundKey }),

  // Unpair this iPhone: the Mac stops its notifications to this phone if it answers within 2 seconds (a failure counts
  // for nothing), then the phone keeps nothing of the Mac, as after a revoked pairing. The Mac keeps its row of the phone.
  unpair: async (_args, store, storage) => {
    await Promise.race([unregisterPush(write).catch(() => undefined), new Promise((resolve) => setTimeout(resolve, 2000))]);
    forget(store, storage);
    return { ok: true };
  },

  undoAnswer: ([ref]) => {
    const holding = answers.get(ref);
    if (!holding || holding.sending) return { ok: false };
    holding.undone = true;
    answers.delete(ref);
    return { ok: true };
  },

  // The answer that `chooseOption` holds goes once its Undo has passed: on the Mac with the revision of the blocker that
  // the person saw at the tap, and for a blocker with a draft or previews the hash of what the person saw (AnswerRequest),
  // which the Mac compares before it approves. A blocker that the agent changed since gets a refusal of the Mac, not the
  // answer, and the chat says why an answer did not go.
  answerBlocker: async ([_chat, choice]) => {
    const ref = choice.slice(choice.indexOf(' ') + 1);
    const holding = answers.get(ref);
    if (!holding || holding.id !== choice || holding.sending) return { ok: false };
    for (let waited = 0; waited < UNDO_WAIT && !hurried.has(holding.id); waited += 250) {
      await new Promise<void>((resolve) => setTimeout(resolve, 250));
      if (holding.undone || answers.get(ref) !== holding) return { ok: false };
    }
    holding.sending = true;
    hurried.delete(holding.id);
    if (!useLive) {
      answers.delete(ref);
      const found = blockerIn(ensure(), ref);
      const option = found?.blocker.options.find((o) => o.id === holding.option);
      if (!found || !option) return { ok: false };
      found.blocker.status = option.answer === 'reject' ? 'rejected' : found.blocker.draft ? 'approved' : 'executed';
      found.blocker.selected = option.label;
      ensure().waits = ensure().waits.filter((w) => w.ref !== ref);
      return { ok: true };
    }
    // The request is the one of the tap. A blocker that lost the option or closed during the wait gets the Mac's refusal.
    const body: Record<string, unknown> = { choice: holding.answer, revision: holding.revision, option_id: holding.optionId };
    if (holding.draftHash) body.draft_hash = holding.draftHash;
    if (holding.previewsHash) body.previews_hash = holding.previewsHash;
    if (holding.taskHash) body.task_hash = holding.taskHash;
    try {
      await answerSent(body, ref);
    } catch (error) {
      answers.delete(ref);
      failures.set(ref, cut(error) ? 'Your answer did not go. Your Mac was out of reach. Choose it again.' : failed(error));
      return { ok: false };
    }
    // The answer stays until a state of the Mac shows the blocker answered.
    return { ok: true };
  },

  // A dismissal is no answer: the blocker closes, and the agent goes on without one (the X of DecisionCard). Only the
  // demo has it: a blocker of a space has no Dismiss (`blockerView`). The demo refuses a blocker that changed since
  // it showed (`seen`).
  dismissBlocker: ([chatId, ref, seen]) => {
    const s = ensure();
    const found = blockerIn(s, ref);
    if (!found || found.chat.id !== chatId || answers.has(ref)) return refused('');
    failures.delete(ref);
    if (useLive) return refused('');
    if (found.blocker.revision !== seen) {
      failures.set(ref, 'Dismissal not confirmed. Try again.');
      return refused('');
    }
    found.blocker.status = 'dismissed';
    s.waits = s.waits.filter((w) => w.ref !== ref);
    return done;
  },

  // Inbox: the blockers that wait, one at a time (DecisionInboxView). The oldest first, and the ones that the person kept
  // for later at the end, in the order they were kept.
  loadInbox: ([live, _version, _media, zero]): Inbox => {
    useLive = live;
    launchAt = zero;
    const s = ensure();
    return { items: inboxItems(s, zeroOf(s, zero)), loaded: !live || liveState !== undefined };
  },

  // The inbox of the member: its issues and pull requests in the order of the Mac (the newest change first). `enabled`
  // is false for a member without a search, and for a Mac that knows no inbox. `fault` is why the Mac could not read GitHub.
  loadIssues: ([live, _version, zero]): Issues => {
    useLive = live;
    const snap = latest ?? keptSnap;
    return {
      enabled: !live || snap?.has?.issues === true, items: issueRows().map((i) => issueView(i, zero)),
      fault: live ? snap?.issues_fault ?? '' : '', loaded: !live || snap !== null,
    };
  },

  // The comments of one item, oldest first (GET /v1/issues/comments). It reads again when the count of the item changes.
  loadIssueComments: async ([id, live, _count, _round, zero]): Promise<IssueComments> => {
    const view = (c: IssueSaid, i: number): IssueComments['comments'][number] => ({
      key: `${c.id ?? i}`, author: c.author, at: c.at !== undefined ? zero + c.at : parse(c.created_at), body: parasOf(c.body ?? ''),
    });
    if (!live) return { id, comments: (demoIssues().said.get(id) ?? []).map(view), error: '' };
    try {
      const answer = (await write('GET', `/v1/issues/comments?id=${encodeURIComponent(id)}`, new Uint8Array())) as { comments?: LvIssueComment[] };
      return { id, comments: (answer.comments ?? []).map(view), error: '' };
    } catch (error) {
      return { id, comments: [], error: cut(error) ? 'The comments did not load. Your Mac was out of reach.' : failed(error) };
    }
  },

  // A checkbox that the person ticked or cleared shows so at once; `actIssue` then sends it.
  showIssueTick: ([id, index, checked]) => {
    const key = `${id} ${index}`;
    issueTicks.set(key, { checked, n: (issueTicks.get(key)?.n ?? 0) + 1 });
    return { ok: true };
  },

  // One act of the member on an item of the inbox (POST /v1/issues/act): `comment` with the words, `tick` with the
  // number of the checkbox, whether it is ticked and its words as the phone showed them, or `close`. `at` is the time of
  // the act, for the demo. The list shows the item of the answer at once. A refusal (409: the issue changed on GitHub) and a cut say why, and a tick goes back.
  actIssue: async ([id, act, words, index, checked, text, at]) => {
    const tick = `${id} ${index}`;
    const ended = (): void => {
      const held = issueTicks.get(tick);
      if (act !== 'tick' || !held) return;
      held.n -= 1;
      if (held.n <= 0) issueTicks.delete(tick);
    };
    if (!useLive) {
      ended();
      const demo = demoIssues();
      const item = demo.items.find((i) => i.id === id);
      if (!item) return { ok: false, error: 'This issue is not in your inbox.', id, act, closed: false };
      const say = (body: string): void => {
        demo.count += 1;
        demo.said.set(id, [...(demo.said.get(id) ?? []), { id: `demo-said-${demo.count}`, author: 'you', body, url: '', created_at: '', at: at - launchAt }]);
        item.comments += 1;
      };
      if (act === 'comment') say(words.trim());
      else if (act === 'tick') {
        item.tasks = item.tasks.map((t) => (t.index === index ? { ...t, checked } : t));
        say(`${checked ? 'Ticked' : 'Cleared'} “${text}”.`);
      } else demo.items = demo.items.filter((i) => i.id !== id);
      item.at = at - launchAt;
      return { ok: true, error: '', id, act, closed: act === 'close' };
    }
    const body: Record<string, unknown> = act === 'comment' ? { id, act, body: words.trim() } : act === 'tick' ? { id, act, index, checked, text } : { id, act };
    const said = JSON.stringify(body);
    const key = issueKeys.get(said) ?? crypto.randomUUID();
    issueKeys.set(said, key);
    try {
      const answer = await issueActSent(body, key);
      issueKeys.delete(said);
      if (answer.closed || answer.item) issueActs.set(id, { item: answer.closed ? null : answer.item ?? null, left: 3 });
      ended();
      return { ok: true, error: '', id, act, closed: answer.closed === true };
    } catch (error) {
      if (!cut(error)) issueKeys.delete(said);
      ended();
      return { ok: false, error: cut(error) ? 'This did not go. Your Mac was out of reach. Try again.' : failed(error), id, act, closed: false };
    }
  },

  // The chat on the screen, or an empty text: the next read of updates names it (`sync`).
  viewChat: ([id]) => {
    viewing = id;
    return id;
  },

  // The count of the blockers of Home (`blockerItems` of app.contract), for the widget.
  shareNeedsYou: ([count], store) => {
    try {
      store.set(NEEDS_YOU, String(count));
    } catch {
      // The widget keeps its last count.
    }
    return count;
  },

  // Reply… of an Inbox blocker (DecisionReplyComposer): the person answers in words (the answer `reply` with the words as `correction`), and the blocker stays open for a choice. The demo puts the words in the
  // chat under a quote of the blocker. `chat` is the chat that shows the words: the Mac moves a reply into the chat of its
  // blocker (team_phones.py, _phone_blocker_thread) and names it in its answer (`thread`).
  replyBlocker: async ([ref, words, seen]) => {
    const text = words.trim();
    if (text === '') return { ok: false, error: '', chat: '' };
    const s = ensure();
    if (answers.has(ref)) return { ok: false, error: '', chat: '' };
    failures.delete(ref);
    if (!useLive) {
      const found = blockerIn(s, ref);
      if (!found || found.blocker.status !== 'pending' || found.blocker.revision !== seen) return { ok: false, error: 'This decision changed. Review it before answering.', chat: '' };
      demoReplies.set(ref, text);
      s.counter += 1;
      const at = newest(found.chat);
      found.chat.messages = [...found.chat.messages, message(`${found.chat.id}-r${s.counter}`, 'text', true, Number.isFinite(at) ? at + SECOND : 0, text, {
        quote: found.blocker.title, quoteAuthor: found.chat.agentName, reads: true,
      })];
      return { ok: true, error: '', chat: found.chat.id };
    }
    // A send again of the same words after a cut keeps the key, so a Mac that took them takes them once.
    const said = `${ref}\n${text}`;
    const key = replyKeys.get(said) ?? crypto.randomUUID();
    replyKeys.set(said, key);
    let sent: Answered;
    try {
      sent = await answerSent({ choice: 'reply', revision: seen, correction: text }, ref, key);
    } catch (error) {
      // A cut leaves no line on the row: the words stay in the bar, and the note there says what to do.
      const why = cut(error) ? 'Your reply did not go. Your Mac was out of reach. Send it again.' : failed(error);
      if (!cut(error)) {
        failures.set(ref, why);
        replyKeys.delete(said);
      }
      return { ok: false, error: why, chat: '' };
    }
    replyKeys.delete(said);
    wrote();
    await readSpaces(tunnel as Tunnel).catch(() => undefined);
    if (latest) liveState = fromSnapshot(latest);
    version += 1;
    // A Mac without `thread` in its answer is older: the read of the spaces finds the reply.
    const chat = sent.bot_id && sent.thread !== undefined ? threadChatId(sent.bot_id.slice(3), sent.thread)
      : liveSpaces.flatMap((t) => t.directs).find((d) => d.messages.some((m) => m.this_mac && m.reply_to === ref))?.id ?? '';
    return { ok: true, error: '', chat };
  },

  // The one Decisions call of the one bar (docs/exact.md, "The Decisions call"; backend/coconut/decide.py): one route
  // of the Mac decides what the words want. `answer` picks an option of the blocker, `choose` with `care` opens the blocker,
  // `open` opens a place, `layout` changes the layout here. `edit`, `ask`, `choose` with `unsure`, a Mac without the
  // route (404), one without its settings file (503), any other failure and an answer that takes over DECIDE_WAIT give
  // `agent`: the words go to the agent as they are. The demo decides with its keyword matcher.
  decideWords: async ([sentence, live, screen, blocker, options, go, json, shown]) => {
    const agent = { sentence, action: 'agent', reason: '', option: '', target: '', targetKind: '', json: '', size: '' };
    let d: Record<string, unknown> | null = null;
    if (!live) d = demoDecision(sentence, blocker, options, go);
    // The route takes 1 to 1,000 characters and a context of at most 32 KiB: longer words go to the agent at once. So do
    // words that are surely for the agent off a blocker (`surelyAsk`): no call waits before their chat starts.
    else if (sentence.length > 1000 || new TextEncoder().encode(screen + blocker + options + go).length > 32 * 1024) return agent;
    else if (blocker === '' && surelyAsk(sentence, go)) return agent;
    else {
      try {
        d = (await Promise.race([
          write('POST', '/v1/decide', { sentence, screen, card: blocker, options, go, peek: false }),
          new Promise<null>((resolve) => setTimeout(() => resolve(null), DECIDE_WAIT)),
        ])) as Record<string, unknown> | null;
      } catch {
        d = null;
      }
    }
    if (!d || typeof d.action !== 'string') return agent;
    // A model that gave nothing (`choose` with `error`): the app's own match, the keyword matcher of the layout.
    if (d.action === 'choose' && d.reason === 'error') {
      const own = matchLocally(sentence, 'live');
      if (!own.isLayout) return agent;
      d = { action: 'layout', element: own.element, operation: own.operation };
    }
    const str = (v: unknown): string => (typeof v === 'string' ? v : '');
    const action = d.action as string;
    if (action === 'answer' && str(d.option) !== '' && str(d.option) !== 'none') return { ...agent, action, option: str(d.option) };
    if (action === 'choose' && d.reason === 'care') return { ...agent, action: 'care' };
    if (action === 'open' && str(d.target) !== '') return { ...agent, action, target: str(d.target), targetKind: str(d.targetKind) };
    if (action !== 'layout') return agent;
    // The step counts from the layout and the text size that the phone shows (`shown`, also during an Undo), so the new
    // size shows at once; `saveLayout` then writes it.
    const base = parsedOf(lastArranged ?? json);
    const text = Object.keys(TEXT_SIZES).find((k) => TEXT_SIZES[k] === shown);
    const now = layoutChange(text ? { ...base, text } : base, str(d.element), str(d.operation));
    if (typeof now === 'string') return { ...agent, action, reason: now };
    lastArranged = JSON.stringify(now);
    return { ...agent, action, json: lastArranged, size: layoutOf(now).textSize };
  },

  // The text size that a sentence chose, as a value, into the Mac's file as it is now (or the phone's own file), so an
  // agent's other edits stay. It answers the file that the phone keeps, or why the Mac refused, and the app then puts
  // the size back.
  // `before` is the phone's file before the sentence, which a phone that keeps its own layout changes.
  saveLayout: async ([json, before, live]) => {
    const want = parsedOf(json);
    const changed = await withField(live, before, () => want);
    const refusedWith = (why: string) => {
      lastArranged = null;
      return { json: '', error: why };
    };
    if (typeof changed === 'string') return refusedWith(changed);
    if (live) {
      try {
        await write('PUT', '/v1/arrangement', { arrangement: changed.file });
      } catch (error) {
        return refusedWith(`The layout did not change: ${failed(error)}`);
      }
    }
    undoField = { before: changed.before, after: fieldOf(changed.now) };
    rawFile = changed.file;
    lastArranged = JSON.stringify(changed.now);
    return { json: lastArranged, error: '' };
  },

  // The demo's space agent answers as a Mac's does: a short message after 2 seconds while its sign stays (demoReply),
  // then the long one 6 seconds later, which ends the sign (demoFollow).
  demoReply: async ([chatId]) => {
    const chat = ensure().chats.get(chatId);
    if (useLive || !chat || chat.kind !== 'direct') return { ok: false, chat: '' };
    await new Promise<void>((resolve) => setTimeout(resolve, 2000));
    const s = ensure();
    s.counter += 1;
    chat.messages = [...chat.messages, message(`${chatId}-a${s.counter}`, 'text', false, newest(chat) + SECOND, 'On it. I am checking the refunds now.', { author: chat.agentName })];
    return { ok: true, chat: chatId };
  },
  demoFollow: async ([chatId]) => {
    const chat = ensure().chats.get(chatId);
    if (useLive || !chat || chat.kind !== 'direct') return { ok: false };
    await new Promise<void>((resolve) => setTimeout(resolve, 6000));
    const s = ensure();
    s.counter += 1;
    chat.messages = [...chat.messages, message(`${chatId}-a${s.counter}`, 'text', false, newest(chat) + SECOND,
      'Done. Two refunds of Friday went to the same buyer:\n\n- **Studio A**: $42, reversed\n- **Studio B**: $38, reversed\n\n| Seller | Refund | State |\n| --- | --- | --- |\n| Studio A | $42 | Reversed |\n| Studio B | $38 | Reversed |\n\nThe check `refunds` found them:\n\n```\nrefunds --day friday --same-buyer --sellers all --since 2026-11-27\n```\n\nBoth sellers have an email from me. Nothing else is open.', { author: chat.agentName })];
    chat.run = null;
    return { ok: true };
  },

  // The layout: the Mac's file once the connection is ready, else the copy that the phone keeps (`local`). The demo, a
  // read that fails and a file that the Mac cannot read keep the phone's copy.
  loadArrangement: async ([live, _round, local]): Promise<Layout> => {
    useLive = live;
    const kept = (): Layout => layoutOf(parsedOf(local));
    if (!live) return kept();
    for (let waited = 0; !connected(); waited += CONNECT_LOOK) {
      if (waited >= CONNECT_WAIT) return kept();
      await new Promise<void>((resolve) => setTimeout(resolve, CONNECT_LOOK));
    }
    try {
      const reply = await (tunnel as Tunnel).request('GET', '/v1/arrangement', headers('GET'));
      if (reply.status !== 200) return kept();
      const body = (await jsonOf(reply)) as { arrangement?: unknown; error?: unknown };
      if (typeof body.error === 'string') return kept();
      lastArranged = null;
      const file = body.arrangement ?? null;
      rawFile = filed(file) ? (file as Record<string, unknown>) : null;
      // A Mac with no file yet keeps the phone's copy, so the text size stays; the next change writes the file.
      if (file === null && parsedOf(local).text) return kept();
      return layoutOf(arrangementOf(file));
    } catch {
      return kept();
    }
  },

  // One bar on or off (the switch of Settings, and Show the tab bar of the bar's plus): one field changed in the Mac's
  // file as it is now, which becomes version 2. The answer is the new file, which the phone keeps too.
  setOneBar: async ([on, json, live]) => {
    const base = lastArranged ?? json;
    const unread = live ? await readRaw() : '';
    if (unread !== '') return { json: base, error: `The layout did not change: ${unread}` };
    const { version: _version, oneBar: _oneBar, ...rest } = rawFile ? arrangementOf(rawFile) : parsedOf(base);
    const now: RawArrangement = on ? { version: VERSION, oneBar: true, ...rest } : rest;
    const { oneBar: _old, ...others } = rawFile ?? {};
    const file = { ...others, version: VERSION, ...(on ? { oneBar: true } : {}) };
    if (live) {
      try {
        await write('PUT', '/v1/arrangement', { arrangement: file });
      } catch (error) {
        return { json: base, error: `The layout did not change: ${failed(error)}` };
      }
    }
    rawFile = file;
    undoField = null;
    lastArranged = JSON.stringify(now);
    return { json: lastArranged, error: '' };
  },

  // Undo of a sentence that changed the layout: the text size goes back, only while the file holds what this phone
  // wrote. The file goes whole to the Mac, and the answer is the new file, which the phone keeps too. A refusal keeps
  // the file as it was and says why.
  restoreLayout: async ([json, live]) => {
    // Changes go one after another, so each one builds on the file that the last one wrote.
    const base = lastArranged ?? json;
    const undo = undoField;
    const one = await withField(live, base, (a) => (undo && fieldOf(a) === undo.after ? arrangementOf({ ...a, text: undo.before }) : 'Your layout changed since, so nothing was undone.'));
    if (typeof one === 'string') return { json: base, error: one };
    if (live) {
      try {
        await write('PUT', '/v1/arrangement', { arrangement: one.file });
      } catch (error) {
        return { json: base, error: failed(error) };
      }
    }
    rawFile = one.file;
    undoField = null;
    lastArranged = JSON.stringify(one.now);
    return { json: lastArranged, error: '' };
  },

  // Save of Edit draft (MessageDraftEditor): only a blocker of the demo has a draft, which changes in memory, as the
  // preview does. From and Reply to change only where the draft has them. The demo refuses a blocker that changed since
  // the sheet opened (`opened`). A blocker of a space has no draft (team_phone_cards.py).
  saveBlockerDraft: async ([chatId, ref, opened, from, to, replyTo, subject, body]) => {
    const changed = 'This draft changed. Open it again before editing.';
    const found = blockerIn(ensure(), ref);
    const draft = found?.blocker.draft;
    if (!found || !draft || found.chat.id !== chatId || found.blocker.status !== 'pending' || answers.has(ref)) return { ok: false, error: changed };
    if (to.trim() === '' || body.trim() === '') return { ok: false, error: '' };
    if (useLive || found.blocker.revision !== opened) return { ok: false, error: changed };
    found.blocker.draft = { via: draft.via, from: draft.from !== '' ? from : draft.from, to, replyTo: draft.replyTo !== '' ? replyTo : draft.replyTo, subject, body };
    found.blocker.revision += 1;
    return { ok: true, error: '' };
  },

  // Model and Effort change the model and the effort of every chat of the demo, in the fixture's catalog. A space has
  // no catalog, so it changes nothing. A new model takes its own default effort.
  setModel: ([_chatId, key]) => {
    const catalog = catalogNow();
    const model = catalog?.models.find((m) => keyOf(m) === key);
    if (!catalog || !model) return refused('');
    return choose(catalog, () => ({ model: model.id, provider: model.provider, reasoning_effort: null }));
  },

  setEffort: ([_chatId, effort]) => {
    const catalog = catalogNow();
    if (!catalog || !(entryOf(catalog, catalog.default)?.reasoning_efforts ?? []).includes(effort)) return refused('');
    return choose(catalog, (s) => ({ model: s.model, provider: s.provider, reasoning_effort: effort }));
  },

  // The request of a change that already shows (`later`). It answers why the Mac refused it, after it put the screen back.
  commitChange: async ([id]) => {
    const change = toSend.get(id);
    toSend.delete(id);
    if (!change) return { id, ok: true, error: '', where: '' };
    let error: string;
    try {
      error = await change.send();
    } catch (e) {
      error = failed(e) || 'Your Mac did not take it.';
    }
    return { id, ok: error === '', error, where: change.where };
  },
};
export const answer: Answer = (source, args, store, storage, native) => sources[source](args, store, storage, native);
