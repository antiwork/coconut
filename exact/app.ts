// The data module of Coconut on Exact. Paired with a Mac, it answers the screens from the state of the Mac's Coconut,
// read through the relay with the tunnel of the Swift app (tunnel.ts, docs/relay-transport.md), and sends messages
// with their files, answers, stops and reads back to it. Before a pairing it shows a pairing code; "Look around with
// demo data" answers from the preview fixture of the Swift app (ios/Coconut/Fixtures/PreviewState.json, copied as
// preview.json) and the Gumroad team of its team preview (team-preview.json), in memory until the app launches again.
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
import { registerPush, relayOrDirect, type PushConfig, type PushSubscription, type RelayRoute } from './push.ts';
import {
  MAX_PAYLOAD, clientToken, connect, fromBase64Url, newBox, newKeys, openBox, pairingPsk, relayTicket, text, toBase64Url, utf8,
  type Box, type Keys, type Link, type Reply, type Setup, type Tunnel,
} from './tunnel.ts';
import preview from './preview.json';
import team from './team-preview.json';

// The relay of Coconut. A pairing setup that names another relay is refused, because the grants name this one.
const RELAY = 'https://coconut-push.gumroad.workers.dev';
const SAVED = 'coconut-pairing';
// The phone's routing key and X25519 key for notifications through the relay, and its last route (push.ts).
const PUSH = 'coconut-push';
// The picked files of a message (app:/tmp/picked), the smaller copies of photos that go to the Mac (UPLOADS), and the
// last state of the Mac (CACHE).
const UPLOADS = 'app:/tmp/upload';
const CACHE = 'app:/data/coconut.db';
// The count of Needs you for the widget (shareNeedsYou). A kept value, because only a write of one reloads the widget.
const NEEDS_YOU = 'coconut-needs-you';
export const grants = [
  `net.fetch ${RELAY}`, 'net.websocket wss://coconut-push.gumroad.workers.dev', `secret.keep ${SAVED}`, `secret.keep ${PUSH}`,
  `secret.keep ${NEEDS_YOU}`, 'fs.read app:/tmp/picked', `fs.read ${UPLOADS}`, `fs.write ${UPLOADS}`, `sqlite.open ${CACHE}`,
  // Notifications through the relay (push.ts): the system prompt, the APNs token and App Attest. A binary built
  // before these grants cannot take an update that has them.
  'device.notifications purpose.notifications', 'device.push', 'device.attestation',
].join('\n');
// How long a read of updates waits for each frame of its answer: the Mac holds it up to 25 seconds (the Swift app
// gives a long poll 45).
const LONG_POLL = 45000;

type Home = Result<'loadHome'>;
type Chat = Result<'loadChat'>;
type Project = Home['agents'][number];
type Row = Home['chats'][number];
type Message = Chat['messages'][number];
type Card = Message['card'][number];
type Photo = Message['photos'][number];
type Draft = Card['drafts'][number];
type Turn = Chat['turn'];
type Live = Result<'sync'>;
type Sock = Result<'socket'>;
type Found = Result<'searchPhone'>;
type FoundCard = Found['cards'][number];
type FoundMessage = Found['messages'][number];
type Span = FoundMessage['runs'][number];
type MacFound = Result<'searchMac'>;
type FoundPages = Result<'searchPages'>;
type FoundPage = FoundPages['pages'][number];
type PageList = Result<'loadPages'>;
type Notify = Result<'loadNotify'>;
type PageFile = Result<'openPage'>;
type PageAsk = Result<'readPageAsk'>;
type Inbox = Result<'loadInbox'>;
type Layout = Result<'loadArrangement'>;
type Business = Result<'loadBusiness'>;
type Todo = Business['todos'][number];
type Tile = Business['finance'][number];
type Bar = Business['volume'][number];
type BizRow = Business['waiting'][number];
type Told = Result<'tellAnswer'>;
type InboxItem = Inbox['items'][number];

// The parts of the fixture that are read here.
// `task`: the task that a tap of the option gives the person's own agent, and `task_hash` its hash (a team card, team_asks.py).
interface FxOption { id: string; label: string; explanation: string; answer?: string; risk?: string | null; risk_level?: string | null; task?: string | null; task_hash?: string | null }
interface FxDecision {
  id: string; bot_id: string; task_id: string; title: string; explanation: string; consequences: string; proposal_preview: string;
  status: string; created_at: string; options: FxOption[]; action_type?: string; resource?: string; context?: string; risk?: string;
  risk_level?: string; uncertainty?: string; recommended_option_id?: string; sources?: Source[]; draft?: RawDraft; previews?: RawPreview[];
}
interface FxArtifact { id: string; task_id: string; title: string; preview: string }
interface FxMessage { id: string; bot_id: string; task_id: string | null; kind: string; role: string; text: string; created_at: string }
interface FxTask { id: string; bot_id: string; status: string; updated_at: string; phase?: string; phase_detail?: string; phase_started_at?: string; turn_started_at?: string }
interface FxBot { id: string; name: string; avatar: string; archived: boolean; unread_count: number; chat_of: string | null; chat_title: string | null }
// What a chat runs with: a model of a provider and its reasoning effort (null: the model's own default).
interface Selection { model: string; provider: string; reasoning_effort: string | null }
// A model of a catalog (`model_catalog` of GET /v1/state/settings, and of the fixture), with the efforts it takes.
interface CatalogModel { id: string; name: string; provider: string; reasoning_efforts: string[]; default_reasoning_effort: string | null }
// The models and the default of every chat: one agent folder runs the chats of a project, so `/model` and `/effort`
// change the default, as in the Swift app (ModelChoice).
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
// The colour of a face (`face` of the rows and the chat): each agent has one of eight soft colours, stable for its id,
// and every conversation of the agent shows it. The main agent is 8 (soft black), a team agent 9 (gray).
const MAIN_TONE = 8;
const PERSON_TONE = 9;
const toneOf = (agentId: string, mainId: string): number => {
  if (agentId !== '' && agentId === mainId) return MAIN_TONE;
  let h = 0;
  for (let i = 0; i < agentId.length; i++) h = (h * 31 + agentId.charCodeAt(i)) >>> 0;
  return h % 8;
};
// AgentLetter.letter: the letter of an avatar (`letter.R`), else the initial of the name.
const letterOf = (avatar: string, name: string): string => {
  const m = /^letter\.([A-Z])$/.exec(avatar);
  return m ? m[1] : (name.trim().slice(0, 1).toUpperCase() || 'A');
};

// BotPhase.label, in plain words: a tool step of any kind is Working (the owner, 2026-11-30: "get rid of this jargon").
// Only thinking before the first step and writing the answer have words of their own.
const PHASES: Record<string, string> = {
  thinking: 'Thinking', working: 'Working', reading: 'Working', editing: 'Working', command: 'Working', testing: 'Working',
  searching: 'Working', browsing: 'Working', memory: 'Working', github: 'Working', helpers: 'Working', writing: 'Writing',
};

// A photo as the data module keeps it: a file of the Mac by its artifact id (`file`), or an address that the view loads
// itself (`url`: a web address, or a picture of the app's assets in the demo).
interface PhotoRef { key: string; file: string; url: string; caption: string; width: number; height: number }
// The parts of a card that the Mac's state and the fixture both give.
interface Source { kind: string; title: string; url?: string | null }
interface RawDraft { channel: string; recipient: string; body: string; sender?: string | null; subject?: string | null; reply_to?: string | null }
interface RawPreview { artifact_id: string; caption: string; width: number; height: number }
interface Opt { id: string; label: string; explanation: string; recommended: boolean; risk: string; reason: string; answer: string; task?: string; taskHash?: string }
// A card as a chat shows it, before the answer that the phone holds for it (`answers`).
interface CardData {
  ref: string; title: string; sources: string[]; diff: string; context: string[]; risk: string; reason: string; stale: boolean;
  previews: PhotoRef[]; draft: Draft | null; options: Opt[]; status: string; refreshing: boolean; decidedBy: string; selected: string;
  outcome: string; earlier: string; revised: boolean; revision: number; draftHash: string; previewsHash: string; agentTask?: string;
  // The kind of the decision (`action_type`): a native approval needs a tap for any choice but no.
  kind?: string;
}
// A row of a chat. `from` joins the photos that one agent sent one after another into one row (Message.photoSender).
// `reads` marks words that the person wrote in the chat, which read it (`unread.mark_read`): not a file, a photo or the
// answer to a card.
interface Msg {
  id: string; kind: string; mine: boolean; author: string; at: number; title: string; body: string; detail: string; failed: boolean;
  sender: string; quote: string; quoteAuthor: string; photos: PhotoRef[]; card: CardData | null; from: string; reads: boolean;
  reactions: string[];
  // The person's own reactions among `reactions`, in a chat with a team agent (absent: all of them).
  chosen?: string[];
  // A question of a card or the tap answer of one (`quiet`): it counts only in Inbox, never in the row of its chat.
  // `entry` is the ID of a message of a chat with a team agent.
  quiet?: boolean;
  // Words of an agent that still come: no reply goes to them yet, and they make no haptic until they end.
  // A row that the service takes no reply or reaction to: a Stop's note of the system shows as words.
  fixed?: boolean;
  streaming?: boolean;
  entry?: string;
}
// The newest message that came from another side and is whole (`heard` of a chat).
const heardOf = (messages: Msg[]): Msg | undefined => [...messages].reverse().find((m) => !m.mine && !m.streaming && m.kind !== 'activity');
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
  project: string;
  projectName: string;
  title: string;
  // The title of the chat itself (Bot.chatLabel), which its header shows; the list names the project before it.
  label: string;
  letter: string;
  face: number;
  messages: Msg[];
  run: Run | null;
  unread: number;
  // The newest message that the person read (`last_read_message_id`): the New line goes under it.
  readMark: string;
  // The person can rename it: an agent of this Mac or a further chat of one, not Coconut and not Personal.
  renamable?: boolean;
  // An archived chat of the Mac. It shows in Idle with the others, but gives its project no place in the picker.
  archived?: boolean;
  muted?: boolean;
  // The messages that a task of the chat holds for its next turn, oldest first: each shows as a bubble of the person
  // with Delivered under it. `coconut` is the Coconut chat.
  queue: Held[];
  coconut: boolean;
  // A conversation with a team agent: the team bot ID of the agent, and the conversation (docs/team-log.md,
  // "Conversations with an agent"): `main`, the ID of one that the person started, or '' on a Mac without them.
  bot?: string;
  thread?: string;
  // The person pinned the chat (Bot.pinned): the Pinned section of the chats tab with sections.
  pinned?: boolean;
}
// A card that waits for the person, with the chat that holds it, the time it was made, and when the person kept it for
// later (`inbox_deferred_at`, 0 for never): Inbox shows those last.
interface Wait { ref: string; chat: string; at: number; later: number }
interface State {
  // The epoch of time 0: null for the fixture, whose 0 is the launch; the server_time of a state of the Mac.
  zero: number | null;
  chats: Map<string, ChatState>;
  projects: Project[];
  waits: Wait[];
  // The name of the first team of the Mac, or empty: the title of the people in the list of agents.
  teamName: string;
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
    sender: '', quote: '', quoteAuthor: '', photos: [], card: null, from: '', reads: false, reactions: [], ...extra,
  };
};

// What the person was looking at when they used Ask Coconut, as one plain line that the agent reads after the words.
// It names a page by its title, key and agent, or a card by its question and agent.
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

// MARK: Cards

// A decision of the Mac's state or of the fixture, as far as a card reads it.
interface RawDecision {
  id: string; title: string; status: string; options: FxOption[]; revision?: number; explanation?: string | null;
  context?: string | null; uncertainty?: string | null; risk?: string | null; risk_level?: string | null; assessment_stale?: boolean | null;
  action_type?: string; resource?: string | null; recommended_option_id?: string | null; sources?: Source[] | null;
  merge_pr_url?: string | null; merge_pr_diff?: { additions: number; deletions: number; changed_files: number } | null;
  draft?: RawDraft | null; draft_hash?: string | null; previews?: RawPreview[] | null; previews_hash?: string | null;
  agent_task_id?: string | null; selected_option_id?: string | null; selected_option_label?: string | null; outcome?: string | null; decided_by?: string | null;
  previous_decision_id?: string | null; replaced_by_decision_id?: string | null; source_refreshing?: boolean | null;
}

// DecisionRisk.label.
const riskLabel = (level: string | null | undefined): string => (level === 'low' ? 'Low risk' : level === 'medium' ? 'Medium risk'
  : level === 'high' ? 'High risk' : level === 'not_assessed' ? 'Risk not assessed' : 'Risk');
const SOURCE_LABELS: Record<string, string> = { email: 'Email', issue: 'Issue', pull_request: 'PR' };
const thousands = (n: number): string => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
const said = (text: string | null | undefined): string => (text ?? '').trim();

// Decision.cardSources: each source once, with a title, and the pull request of a merge card when no source names it.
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

// Decision.cardOptions: the recommended option first. A file card without options takes Save file and Do not save, and
// a draft card takes Send and Discard (MessageDraftActions), whatever options it names.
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

// A card from a decision. `all` names the cards of the state, for the earlier choice of a follow-up.
const cardOf = (d: RawDecision, all: Map<string, RawDecision>): CardData => {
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
    revised: !!d.replaced_by_decision_id, revision: d.revision ?? 0, draftHash: d.draft_hash ?? '', previewsHash: d.previews_hash ?? '', agentTask: d.agent_task_id ?? '', kind: d.action_type ?? '',
  };
};

// The answers that the phone holds for cards, by card (OutgoingAnswer): the option, its label, the request as the
// person made it at the tap (AnswerRequest: the answer, the option that it names, the revision and the hashes of the
// card that showed), and whether it still waits for its Undo or goes to the Mac. `failures` say why the last answer to a card did not go, and `dismissed` are the cards that the person
// dismissed until the Mac says so.
interface Answering {
  id: string; option: string; label: string; answer: string; optionId: string | null; revision: number; draftHash: string; previewsHash: string;
  taskHash: string; sending: boolean; undone: boolean;
}
const answers = new Map<string, Answering>();
let choices = 0;
const failures = new Map<string, string>();
const dismissed = new Set<string>();
// How long an answer waits for its Undo before it goes (AppStore.answerUndoSeconds).
const UNDO_WAIT = 10000;

// DecisionSelection: the receipt of a card that is not pending, its mark, and whether it is dimmed.
const SERVICE_DECIDERS = new Set(['cancellation', 'archive', 'workflow_permission']);
const CHOICES = new Set(['approved', 'executed', 'rejected', 'modified', 'replied']);
// The status of the turn of an option's task, as the receipt names it.
const AGENT_TASK: Record<string, string> = { completed: 'done', failed: 'failed', cancelled: 'stopped', needs_you: 'asks you' };
const receiptOf = (c: CardData, gone: boolean, choosing: string): { label: string; mark: string; dim: boolean; note: string } => {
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
const IMAGE_NAME = /\.(png|jpe?g|gif|webp|heic)$/i;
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

// TranscriptPresentation.visibleMessages: what a chat leaves out. A reply still streaming without words, a card that the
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
  const projects: Project[] = [];
  const waits: Wait[] = [];
  const bySent = (a: FxMessage, b: FxMessage): number => (a.created_at < b.created_at ? -1 : a.created_at > b.created_at ? 1 : 0);
  const all = new Map<string, RawDecision>(fx.decisions.map((d) => [d.id, d]));

  for (const bot of fx.bots) {
    const letter = letterOf(bot.avatar, bot.name);
    const messages = fx.messages.filter((m) => m.bot_id === bot.id).sort(bySent).map((m): Msg => {
      const at = rel(m.created_at);
      // A card and a file are messages with no words: the task they belong to names them.
      const decision = m.kind === 'decision' ? fx.decisions.find((d) => d.task_id === m.task_id) : undefined;
      const artifact = m.kind === 'artifact' ? fx.artifacts.find((a) => a.task_id === m.task_id) : undefined;
      if (decision) return message(m.id, 'decision', false, at, '', { card: cardOf(decision, all) });
      if (artifact) return message(m.id, 'artifact', false, at, artifact.preview, { title: artifact.title });
      return message(m.id, m.kind === 'activity' ? 'activity' : 'text', m.role === 'user', at, m.text, { reads: m.role === 'user' && m.kind === 'text' });
    });
    const agent = bot.chat_of ?? bot.id;
    if (!bot.chat_of) projects.push({ id: bot.id, name: bot.name, letter, face: toneOf(bot.id, DEMO_MAIN) });
    const label = bot.chat_of ? said(bot.chat_title) || UNTITLED : bot.name;
    // The New line goes under the newest message that the person read: the fixture counts the unread ones.
    const read = bot.unread_count > 0 ? messages[messages.length - 1 - bot.unread_count] : undefined;
    chats.set(bot.id, {
      id: bot.id, kind: 'agent', project: bot.chat_of ?? bot.id, projectName: bot.name, title: bot.chat_of ? `${bot.name} · ${label}` : bot.name,
      label, letter, face: toneOf(agent, DEMO_MAIN), messages, run: null, unread: bot.unread_count, readMark: read?.id ?? '',
      queue: [], coconut: false, renamable: true,
    });
    for (const d of fx.decisions) {
      if (d.bot_id === bot.id && d.status === 'pending') waits.push({ ref: d.id, chat: bot.id, at: rel(d.created_at), later: 0 });
    }
  }
  demoExtras(chats, rel, waits);
  // The demo's main agent, Coconut: the fixture of the Swift app has none.
  projects.unshift({ id: DEMO_MAIN, name: 'Coconut', letter: 'C', face: MAIN_TONE });
  chats.set(DEMO_MAIN, {
    id: DEMO_MAIN, kind: 'agent', project: DEMO_MAIN, projectName: 'Coconut', title: 'Coconut', label: 'Coconut', letter: 'C', face: MAIN_TONE,
    run: null, unread: 0, readMark: '', queue: [], coconut: true,
    messages: [
      message('demo-main-1', 'text', true, -20 * HOUR, 'Water the plants tonight', { reads: true }),
      message('demo-main-2', 'text', false, -20 * HOUR + MINUTE, 'Added to your to-dos for tonight.'),
      message('demo-main-3', 'text', true, -50 * MINUTE, 'Find out which sellers the Friday refunds touched.', { reads: true }),
      message('demo-main-4', 'text', false, -49 * MINUTE, 'I am matching the refunds to their sellers now.'),
      message('demo-main-6', 'document', false, -48 * MINUTE, '', { title: 'Revenue by category', detail: 'preview-revenue' }),
      // The card of a question of the team agent Gumclaw, as the Mac makes it in the Coconut conversation.
      message('demo-main-7', 'decision', false, -12 * MINUTE, '', {
        quiet: true,
        card: {
          ref: 'demo-team-ask', title: 'Refund the two orders of Studio A?', sources: [], diff: '', context: ['Gumclaw asks you in Antiwork.', 'Two refunds wait. Both are under $50.'],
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

  // The first agent has a card that waits for 5 hours, and a turn before it that stopped on an error of the model's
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

  // A team has no chat of people (people write to people in Messages): the demo has its team agent only.
  // The team agent of the team's Mac for a team only, in its one-to-one conversation (`openDirect`).
  chats.set(DEMO_TEAM_AGENT, {
    id: DEMO_TEAM_AGENT, kind: 'direct', project: '', projectName: 'Gumclaw', title: 'Gumclaw', label: 'Gumclaw', letter: 'G',
    face: PERSON_TONE, run: null, unread: 1, readMark: '', queue: [], coconut: false, bot: DEMO_TEAM_AGENT.slice(3), thread: 'main',
    messages: [
      message(`${DEMO_TEAM_AGENT}-1`, 'text', true, -26 * MINUTE, 'Which sellers got the Friday refund twice?', { reads: true }),
      message(`${DEMO_TEAM_AGENT}-2`, 'text', false, -25 * MINUTE, 'Two: **Studio A** and **Studio B**. I reversed the second refund of each and wrote to both.', { author: 'Gumclaw' }),
      // A question of a card, which waits in Inbox (`demo-team-ask` of the Coconut conversation).
      message(`${DEMO_TEAM_AGENT}-3`, 'asked', false, -12 * MINUTE, '- Refund both\n- Wait for Monday', { title: 'Refund the two orders of Studio A?', author: 'Gumclaw', quiet: true, entry: 'demo-ask-refund' }),
    ],
  });
  // A conversation that the person started with the team agent, with a card that the person answered by a tap.
  const offsite = `${DEMO_TEAM_AGENT}-demooffsite`;
  chats.set(offsite, {
    ...(chats.get(DEMO_TEAM_AGENT) as ChatState), id: offsite, title: 'Plan the team offsite', label: 'Plan the team offsite', unread: 0, thread: 'demooffsite',
    messages: [
      message(`${offsite}-1`, 'text', true, -3 * HOUR, 'Plan the team offsite\nTwo days in May, for 8 people.', { reads: true }),
      message(`${offsite}-2`, 'text', false, -3 * HOUR + MINUTE, 'Two hotels have rooms for 8 on 14 and 15 May. **Lakeside** is quieter, **City Center** is closer to the office.', { author: 'Gumclaw' }),
      message(`${offsite}-3`, 'asked', false, -3 * HOUR + MINUTE, '- Lakeside\n- City Center', { title: 'Which hotel?', author: 'Gumclaw', quiet: true }),
      message(`${offsite}-4`, 'chose', true, -3 * HOUR + 3 * MINUTE, 'Lakeside', { quiet: true }),
      message(`${offsite}-5`, 'text', false, -3 * HOUR + 4 * MINUTE, 'Booked **Lakeside** for 14 and 15 May. I will send the agenda tomorrow.', { author: 'Gumclaw' }),
    ],
  });
  return { zero: null, chats, projects, waits, teamName: team.name, counter: 0, mainId: DEMO_MAIN };
};

// What the demo shows besides the fixture, so its chats have the parts that the fixture lacks: a photo, a page of the
// Library and a draft card in Payouts, and a background process that finished and a card with a source, a risk, a recommended option and a
// preview in a chat of Releases. The pictures are in the app's assets (assets/demo), charts of the numbers that the
// fixture's messages give.
const demoExtras = (chats: Map<string, ChatState>, rel: (iso: string) => number, waits: Wait[]): void => {
  const add = (chatId: string, row: Msg): void => {
    const chat = chats.get(chatId);
    if (!chat) return;
    chat.messages = [...chat.messages, row].sort((a, b) => a.at - b.at);
    if (row.card?.status === 'pending') waits.push({ ref: row.card.ref, chat: chatId, at: row.at, later: 0 });
  };
  const card = (ref: string, extra: Partial<CardData>): CardData => ({
    ref, title: '', sources: [], diff: '', context: [], risk: '', reason: '', stale: false, previews: [], draft: null, options: [],
    status: 'pending', refreshing: false, decidedBy: '', selected: '', outcome: '', earlier: '', revised: false, revision: 1, draftHash: '',
    previewsHash: '', ...extra,
  });
  const payouts = '00000000-0000-4000-8000-000000000003';
  add(payouts, message('demo-photo-payouts', 'photos', false, rel('2026-09-08T11:21:00Z'), '', {
    photos: [{ key: 'url:assets/demo/failed-payouts.png', file: '', url: 'assets/demo/failed-payouts.png', caption: 'Failed payouts by reason', width: 1260, height: 810 }],
    from: `assistant:${payouts}`,
  }));
  add(payouts, message('demo-page-payouts', 'document', false, rel('2026-09-08T11:23:00Z'), '', {
    title: 'Revenue by category', detail: 'preview-revenue', from: `assistant:${payouts}`,
  }));
  add(payouts, message('demo-card-payouts', 'decision', false, rel('2026-09-08T11:26:00Z'), '', {
    card: card('demo-draft-payouts', {
      title: 'Reply to the seller about the missing payout?',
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
  const sidekiq = '00000000-0000-4000-8000-000000000004';
  // A long reply of Releases, in several bubbles: a line, a list with its lead-in, a code block and a closing question.
  add('00000000-0000-4000-8000-000000000001', message('demo-long-releases', 'text', false, rel('2026-09-08T11:40:00Z'),
    'Here is the retry fix.\n\nWhat changed:\n- The job keeps its idempotency key after a timeout.\n- A second try reuses the key, so the payment goes out once.\n\n'
    + '```ruby\nkey = payout.idempotency_key ||= SecureRandom.uuid\n```\n\nAll 212 payout specs pass.\n\nShall I open the pull request?'));
  add(sidekiq, message('demo-process-queues', 'process', false, rel('2026-09-08T09:00:00Z'), 'Finished in store · 4s', {
    title: 'bin/rails runner Jobs.queues', detail: 'cd ~/store && bin/rails runner \'Jobs.queues.each { |q| puts "#{q.name} #{q.size}" }\'',
    from: `assistant:${sidekiq}`,
  }));
  add(sidekiq, message('demo-card-webhooks', 'decision', false, rel('2026-09-08T09:07:00Z'), '', {
    card: card('demo-webhooks', {
      title: 'Turn off webhooks for the seller\'s endpoint?',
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
const emptyState = (): State => ({ zero: null, chats: new Map(), projects: [], waits: [], teamName: '', counter: 0, mainId: '' });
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
// A message that did not go stays under its rows with the reason, in a chat with an agent of the person or a team's.
const notSent = (chatId: string, mine: Outgoing | null | undefined, at: number, error: unknown): void => {
  if (mine) {
    mine.failed = true;
    mine.rows = [...mine.rows, message(`${mine.rows[0]?.id ?? 'out'}-f`, 'activity', false, launchAt + at, `Not sent: ${failed(error)}`)];
  }
  showOutgoing(chatId);
};

// MARK: Delivered and Read

// The messages of the person that a task of the Mac held for its next turn at any time this launch, with that task.
const everHeld = new Map<string, string>();
const taken = new Set<string>();

// The newest message that is no notice: the age and the place of the row of a chat.
const newest = (chat: ChatState): number => chat.messages.reduce((t, m) => (m.kind === 'notice' ? t : Math.max(t, m.at)), -Infinity);
// The newest message of the talk of a chat: a card and its tap answer do not move its row.
const newestTalk = (chat: ChatState): number => chat.messages.reduce((t, m) => (m.kind === 'notice' || m.quiet ? t : Math.max(t, m.at)), -Infinity);

// The line under the name of a chat: the newest text, with 'You: ' for the person's own (ChatRowText). A photo reads as Photo, with its
// caption (MessagePhoto.preview).
const lastLine = (chat: ChatState): string => {
  for (let i = chat.messages.length - 1; i >= 0; i--) {
    const m = chat.messages[i];
    // The Coconut conversation shows its last answer, not the person's words. A card and its tap answer count only in
    // Inbox.
    if ((chat.coconut && m.mine) || m.quiet) continue;
    const photo = m.kind === 'photos' ? m.photos[m.photos.length - 1] : undefined;
    const text = photo ? (photo.caption === '' ? 'Photo' : `Photo: ${photo.caption}`) : m.kind === 'text' ? m.body.trim() : '';
    if (text === '') continue;
    // The line is plain text: the bold of a word in the Markdown goes.
    return (m.mine ? 'You: ' : '') + text.replace(/\*\*([^*]+)\*\*/g, '$1').replace(/\s+/g, ' ');
  }
  return 'No messages yet';
};

// The line under the name of a chat (BotRowSubtitle): one fact in bold, then the last message, as the second line of
// Messages. The fact is only about now: Working… while a turn runs. A turn that stopped is a row of its chat where it happened, never a fact of the row (the
// owner, 2026-12-01: a failure of the morning showed "Blocked or failed." all day). A card that waits is no fact of a
// row: it counts only in Inbox (the owner, 2026-12-01). `status` is working or idle. A working
// row times its turn (`step`), as BotContactRow does.
const rowOf = (s: State, chat: ChatState, zero: number): Row => {
  const status = chat.run ? 'working' : 'idle';
  const [lead, line] = chat.run ? ['Working…', lastLine(chat)]
    : ['', lastLine(chat)];
  const at = newestTalk(chat);
  return {
    // One row is one conversation: an agent's main conversation is titled by the agent, a further one by its topic with
    // the agent's name under it (`agent`). So is a team agent's.
    id: chat.id, kind: chat.kind, title: chat.label,
    agent: (chat.kind === 'agent' && chat.id !== chat.project) || isAgentThread(chat) ? chat.projectName : '',
    letter: chat.letter, face: chat.face, lead, line, status,
    // A muted chat counts no unread, as in the Swift app (BotChatMute.unread): no badge, and it does not move up.
    active: chat.run !== null, unread: chat.muted === true ? 0 : chat.unread, at: Number.isFinite(at) ? zero + at : zero, empty: !Number.isFinite(at),
    step: status === 'working' && chat.run ? zero + (chat.run.turnAt ?? chat.run.startedAt) : 0,
    // The section of the chats tab with sections (ChatList.sections): Working, Pinned, Unread, else Chats.
    section: chat.run !== null ? 'Working' : chat.pinned === true ? 'Pinned' : (chat.muted === true ? 0 : chat.unread) > 0 ? 'Unread' : 'Chats',
    pinned: chat.pinned === true,
    canDelete: (chat.kind === 'agent' && !chat.coconut) || hasThreads(chat),
  };
};

// The projects with the newest chat first: the picker lists them so, and the first is where a message goes by default.
// An archived chat does not count, as in AgentChats.activity.
const ordered = (s: State): Project[] => {
  const latest = (p: Project): number => Array.from(s.chats.values()).filter((c) => c.project === p.id && !c.archived).reduce((t, c) => Math.max(t, newest(c)), -Infinity);
  return [...s.projects].sort((a, b) => latest(b) - latest(a) || (a.name < b.name ? -1 : 1));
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
// The harness home's. The flagged bot is named Coconut, and the home's project Personal (the Mac may name it "New chat").
const agentName = (b: LvBot): string => (b.coconut === true ? 'Coconut' : b.project_key === 'personal' ? 'Personal' : b.name);
// The agents that take a new chat (POST /v1/bots/<id>/chats). A Mac without `chats` takes new chats only in a project.
const newChats = new Set<string>();
// The project that each agent of the Mac serves, by the key that the Mac gives it (`project_key`), but for Coconut's
// own: Ask Coconut offers them.
const projectKeys = new Map<string, string>();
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
interface Snapshot { server_time: string; cursor: number; model: string | null; bots: LvBot[]; messages: LvMessage[]; tasks: LvTask[]; decisions: LvDecision[]; artifacts: LvArtifact[] }
// An answer of `GET /v1/updates` (X-Coconut-Updates 4, StateUpdates.swift): the changes after `after` up to `cursor`, or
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
}

// MARK: Teams

// The team agents of each active team of the Mac (GET /v1/team/rooms), read with the state and again when the Mac
// says that a team changed. A team has no chat of people: people write to people in Messages.
// The reactions on a message of a direct chat with a team agent: one item for each emoji, `mine` when the person has it.
interface LvReaction { emoji: string; mine: boolean }
const reactionView = (r?: LvReaction[] | null): { reactions: string[]; chosen: string[] } => ({
  reactions: (r ?? []).map((x) => x.emoji), chosen: (r ?? []).filter((x) => x.mine).map((x) => x.emoji),
});
interface LvTeamBot { id: string; name: string; this_mac?: boolean; direct?: boolean }
// A chat with a team agent of the list of the rooms (`bot_directs`): one with a message that shows. `typing` of a chat with
// an agent is the seconds left of the agent's typing sign, which its Mac writes while a turn runs (docs/team-log.md, rule
// 12 of "The Mac for a team only"), or null.
interface LvDirectSummary { member: string; member_name: string; bot?: string; bot_name?: string; unread: number; typing?: number | null }
// `direct_files`: the chats with its agents take photos and files (a phone member of a Mac for a team only).
interface LvRoom { room: string; name: string; state: string; bots?: LvTeamBot[]; bot_directs?: LvDirectSummary[]; direct_files?: boolean }
interface LiveTeam { room: string; name: string; directs: LiveDirect[] }
// A direct chat of this Mac's person with a team agent of a Mac for a team only (docs/team-log.md, "Direct chat with an
// agent"). `other` is its team bot ID. Its route is /v1/team/rooms/<room>/directs/<other>.
// `card` is `ask` for the question of a card and `answer` for the option that the person tapped (only with `thread`).
interface LvDirectMessage {
  id: string; first: number; this_mac: boolean; text: string; created_at: string; card?: string | null; reply?: { this_mac: boolean; text: string } | null;
  reactions?: LvReaction[] | null;
  // The photos and files of the message, from a Mac that takes them in this chat (`direct_files` of the room).
  files?: Array<{ id: string; name: string; type: string | null; size: number; width: number | null; height: number | null }> | null;
}
// A conversation with a team agent of `GET <chat>/threads`, newest first.
interface LvThread { id: string; title: string | null; unread: number }
// One conversation with a team agent. A Mac with conversations names each of them
// (`thread`: `main` or the ID that the person started, `title` its first line); an older Mac has one ('').
interface LiveDirect {
  id: string; room: string; other: string; name: string; unread: number; messages: LvDirectMessage[]; thread: string; title: string;
  typing: boolean; files?: boolean;
}
let liveTeams: LiveTeam[] = [];
const TEAM_PAGE = 50;
// The demo's team agent, by the id that `openDirect` opens for the team bot ID `t-gumroad-gumclaw`.
const DEMO_TEAM_AGENT = 'dm-t-gumroad-gumclaw';
// A conversation with a team agent: `dm-<team bot ID>` (`t-<room>-<entry>`), and a further one `dm-<team bot ID>-<thread>`.
const threadChatId = (bot: string, thread: string): string => (thread === '' || thread === 'main' ? `dm-${bot}` : `dm-${bot}-${thread}`);
// The conversations that the person deleted (archived on this Mac): the list of the Mac leaves them out, so the phone
// keeps each one for Restore until the list has it again.
const archivedThreads = new Map<string, LiveDirect>();
// The original conversation with a team agent, which stands for the agent (the pencil's menu, a link of a page).
// A conversation with a team agent on a Mac with conversations: Delete archives it on that Mac.
const hasThreads = (c: ChatState): boolean => c.kind === 'direct' && c.bot !== undefined && (c.thread ?? '') !== '';
const isAgentMain = (c: ChatState): boolean => c.kind === 'direct' && c.id.startsWith('dm-t-') && !isAgentThread(c);
// A further conversation with a team agent, which the person started.
const isAgentThread = (c: ChatState): boolean => c.kind === 'direct' && c.thread !== undefined && c.thread !== '' && c.thread !== 'main';
// A card conversation: a further conversation with a team agent that Reply in chat of a card started. Its first message
// (the conversation is the entry ID of that message) is the person's answer to a question of the agent, so it quotes
// the question, whose first line is the card's title. The question is its name. '' for any other chat, and for one
// whose first message is older than the page that the phone read.
const cardTitleOf = (c: ChatState): string => {
  const first = isAgentThread(c) ? c.messages.find((m) => m.entry === c.thread) : undefined;
  return first && first.mine && first.quote !== '' && first.quoteAuthor === c.projectName ? first.quote : '';
};
const named = (c: ChatState): ChatState => {
  const card = cardTitleOf(c);
  return card === '' ? c : { ...c, title: card, label: card };
};
// A card conversation waits for nothing when its newest message is the agent's, nothing of it is unread, the agent
// does not work, and no card of a question in it waits in Inbox. Then leaving it closes it (`closeCardChat`).
// An agent that asks again with the key of its card changes that card, so of the questions with the title of pending
// cards only the newest ones, one for each card, wait; an older form of the question waits for nothing.
const settled = (s: State, c: ChatState): boolean => {
  const last = [...c.messages].reverse().find((m) => !m.quiet && m.kind !== 'notice');
  const titles = s.waits.map((w) => cardIn(s, w.ref)?.card).filter((d) => d?.status === 'pending').map((d) => d?.title.trim() ?? '');
  const asked = [...s.chats.values()].filter((d) => d.kind === 'direct' && d.id.startsWith('dm-t-'))
    .flatMap((d) => d.messages).filter((m) => m.kind === 'asked').sort((a, b) => b.at - a.at);
  const waiting = new Set(asked.filter((m, i) => titles.filter((t) => t === m.title.trim()).length
    > asked.slice(0, i).filter((n) => n.title.trim() === m.title.trim()).length));
  return !!last && !last.mine && c.unread === 0 && !c.run && !(useLive && directOf(c.id)?.typing)
    && !c.messages.some((m) => waiting.has(m));
};

// False while no read of the teams ended. A read ends only after all its requests, so a read that failed, or that a new
// round let go, leaves the teams as they were; the next round then reads them again, also with no team change.
let teamsRead = false;
const readTeams = async (mac: Tunnel): Promise<void> => {
  teamsRead = false;
  // `X-Coconut-Team: direct` asks for the direct chats (APIClient), as the Swift app does.
  const reply = await mac.request('GET', '/v1/team/rooms', headers('GET', { 'X-Coconut-Team': 'direct' }));
  teamsRead = reply.status !== 200;
  if (teamsRead) return;
  const rooms = (((await jsonOf(reply)) as { rooms?: LvRoom[] }).rooms ?? []).filter((r) => r.state === 'active');
  const teams: LiveTeam[] = [];
  for (const r of rooms) teams.push({ room: r.room, name: r.name, directs: await directsOf(mac, r) });
  liveTeams = teams;
  teamsRead = true;
};

// The direct chats of a room: each team agent that answers direct messages, and each chat with one that has messages,
// with the newest page of those messages. An older Mac can still list a chat of two people (`directs`): it shows nowhere.
const directsOf = async (mac: Tunnel, r: LvRoom): Promise<LiveDirect[]> => {
  const found = new Map<string, LiveDirect>();
  const add = (other: string, name: string, unread: number, typing = false): void => {
    const known = found.get(other);
    if (known) Object.assign(known, { unread, typing });
    else found.set(other, { id: threadChatId(other, ''), room: r.room, other, name, unread, messages: [], thread: '', title: '', typing, files: r.direct_files === true });
  };
  for (const b of (r.bots ?? []).filter((b) => b.direct === true && !b.this_mac).sort((a, b) => a.name.localeCompare(b.name))) add(b.id, b.name, 0);
  for (const d of r.bot_directs ?? []) if (d.bot) add(d.bot, d.bot_name ?? d.member_name, d.unread ?? 0, (d.typing ?? 0) > 0);
  const talked = new Set((r.bot_directs ?? []).map((d) => d.bot ?? ''));
  const more: LiveDirect[] = [];
  for (const d of found.values()) {
    if (!talked.has(d.other)) continue;
    const base = `/v1/team/rooms/${encodeURIComponent(r.room)}/directs/${encodeURIComponent(d.other)}`;
    const read = async (thread: string): Promise<LvDirectMessage[]> => {
      const page = await mac.request('GET', `${base}/messages?limit=${TEAM_PAGE}${thread === '' ? '' : `&thread=${encodeURIComponent(thread)}`}`, headers('GET'));
      return page.status === 200 ? (((await jsonOf(page)) as { messages?: LvDirectMessage[] }).messages ?? []) : [];
    };
    // A team agent on a Mac with conversations: each one that the list of the Mac has. An older Mac answers 404, and
    // the chat stays one conversation.
    const listed = await mac.request('GET', `${base}/threads`, headers('GET'));
    if (listed.status !== 200) {
      d.messages = await read('');
      continue;
    }
    d.thread = 'main';
    d.unread = 0;
    for (const t of ((await jsonOf(listed)) as { threads?: LvThread[] }).threads ?? []) {
      const into = t.id === 'main' ? d : { ...d, id: threadChatId(d.other, t.id), thread: t.id, title: t.title ?? '' };
      into.unread = t.unread ?? 0;
      into.messages = await read(t.id);
      archivedThreads.delete(into.id);
      if (into !== d) more.push(into);
    }
  }
  return [...found.values(), ...more];
};
const directOf = (chatId: string): LiveDirect | undefined => liveTeams.flatMap((t) => t.directs).find((d) => d.id === chatId) ?? archivedThreads.get(chatId);
// The conversation that a write names: none on a Mac without conversations.
const threadOf = (d: LiveDirect): { thread?: string } => (d.thread === '' ? {} : { thread: d.thread });
// A message of a direct chat as a row. The question of a card is a quiet card row (`asked`: its first line is the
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
  // A message that answers another one quotes its first line, as a reply to a card does.
  const quote = { ...(m.reply ? { quote: m.reply.text.split('\n')[0], quoteAuthor: m.reply.this_mac ? 'You' : d.name } : {}), ...reactionView(m.reactions) };
  // A message that the Coconut agent wrote for the person (team_directs.team_seat) names it over the bubble.
  const seat = m.this_mac ? SEAT.exec(m.text) : null;
  if (seat) return message(id, 'text', true, at, m.text.slice(seat[0].length), { author: seat[1], entry: m.id, ...quote });
  return message(id, 'text', m.this_mac, at, m.text, { author: m.this_mac ? '' : d.name, entry: m.id, ...quote });
};
// The route of each photo of a chat with a team agent, by its file key: the phone loads it from there (fetchPhoto).
const directPaths = new Map<string, string>();
// The route and the name of each other file of a chat with a team agent, by the id of its row (openFile).
const directFiles = new Map<string, { path: string; name: string }>();
// A message of a direct chat with its files: its words, one row of its photos, and a card for each other file.
const directRows = (d: LiveDirect, m: LvDirectMessage, at: number): Msg[] => {
  const files = m.files ?? [];
  if (files.length === 0) return [directRow(d, m, at)];
  const base = `/v1/team/rooms/${encodeURIComponent(d.room)}/directs/${encodeURIComponent(d.other)}/messages/${encodeURIComponent(m.id)}/files/`;
  const pictures = files.filter((f) => (f.type ?? '').startsWith('image/') || IMAGE_NAME.test(f.name));
  const photos = pictures.map((f): PhotoRef => {
    const file = `d${m.id}${f.id}`;
    directPaths.set(file, base + encodeURIComponent(f.id));
    return { key: `file:${file}`, file, url: '', caption: '', width: f.width ?? 0, height: f.height ?? 0 };
  });
  const author = m.this_mac ? '' : d.name;
  return [
    ...(m.text === '' ? [] : [directRow(d, m, at)]),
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
    const cards = new Set(page.removed_decisions ?? []);
    const files = new Set(page.removed_artifacts ?? []);
    next.decisions = merge(page.decisions ?? [], snap.decisions).filter((d) => !cards.has(d.id));
    next.artifacts = merge(page.artifacts ?? [], snap.artifacts).filter((a) => !files.has(a.id));
  } else {
    if (page.decisions) next.decisions = page.decisions;
    if (page.artifacts) next.artifacts = page.artifacts;
  }
  return next;
};

// The decisions and tasks of the Mac's state, for the writes: a card's options and revision, a chat's running task.
const decisions = new Map<string, LvDecision>();
const running = new Map<string, string>();
// The messages of the Mac that the search leaves out (OmniSearch.localMessages): one that streams, and one of another
// kind than text, which its row may still show as words.
const unsearched = new Set<string>();
// The queued messages that the person removed, with the rows of their files: they leave the chat at once, and the ids
// go once the Mac's state no longer has the messages.
const dropped = new Set<string>();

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

// The models of the Mac (`model_catalog` of GET /v1/state/settings) and the model of each chat that has one of its own,
// read with the state. The demo's are the fixture's, which `/model` and `/effort` change in memory.
let macCatalog: Catalog | null = null;
const macModels = new Map<string, Selection>();
// The time on the Mac of the last read of its settings: as in the Swift app, they are read again at most once a
// minute, and at once when an update says that they changed.
let settingsAt = -Infinity;
let demoCatalog: Catalog | null = null;
const catalogNow = (): Catalog | null => {
  if (useLive) return macCatalog;
  if (!demoCatalog) demoCatalog = { default: { ...fx.model_catalog.default }, models: fx.model_catalog.models };
  return demoCatalog;
};
const entryOf = (catalog: Catalog, s: Selection): CatalogModel | undefined => catalog.models.find((m) => m.id === s.model && m.provider === s.provider);
// A model in the Model menu: its provider and its id, as ModelCatalogEntry.selectionKey.
const keyOf = (m: { provider: string; id: string }): string => `${m.provider}\u001f${m.id}`;
// The name of the model of a chat, as the working line shows it: its own model on the Mac, else the default.
const modelOfChat = (id: string): string => {
  const catalog = catalogNow();
  const selection = (useLive ? macModels.get(id) : undefined) ?? catalog?.default;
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
// The messages to a team agent that its Mac accepted and that no read of the chat holds yet.
const accepted = (chatId: string): Outgoing[] => (outgoing.get(chatId) ?? []).filter((o) => o.went);
// The number of the last send, for the ids of its rows (`out-<n>`). Each state of the Mac counts its own rows from 0
// again, and the rows of a send outlive states.
let sends = 0;
const shows = (snap: Snapshot, chatId: string, send: Outgoing): boolean => snap.messages.some((m) =>
  m.bot_id === chatId && m.role === 'user' && m.kind === 'text' && m.text.trim() === send.text && !send.before.has(m.id));
// A message that shows and has yet to go, by its chat: what `queueMessage` took for `sendMessage`, and its rows in a
// chat of the Mac. `at` is from the launch.
// `reply` is the message that it answers: its ID in an agent's chat, its entry in a chat with a team agent, or empty.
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
    if (m.kind === 'decision' && m.decision_id && decisions.get(m.decision_id)?.status === 'replied') return false;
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

// The names that the person gave and the Mac does not show yet, and the name before each rename that has yet to go.
const renames = new Map<string, string>();
const namedFrom = new Map<string, string>();
// A new name of a chat in this phone's state: an agent's goes to each of its chats, its row and its place in the menus.
const relabel = (s: State, chat: ChatState, to: string): void => {
  if (chat.id === chat.project) {
    for (const c of s.chats.values()) if (c.project === chat.id && c.id !== chat.id) Object.assign(c, { projectName: to, title: `${to} · ${c.label}` });
    for (const p of s.projects) if (p.id === chat.id) p.name = to;
    Object.assign(chat, { projectName: to, title: to, label: to });
  } else Object.assign(chat, { label: to, title: `${chat.projectName} · ${to}` });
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

// A message of the Mac as a row of its chat (TranscriptMessageRow): a photo, a card, a file, a page of the Library, a
// background process that ended, an activity line or a bubble. `names` are the names of the Mac's agents.
const rowOfMessage = (m: LvMessage, at: number, artifacts: Map<string, LvArtifact>, names: Map<string, string>, handoff?: (m: LvMessage) => { id: string; title: string } | null): Msg => {
  // A hand-off of an agent to another one in its own chat: a link row to the conversation that took the work.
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
  // The message that this one answers: a card that the person answered in words, or a quoted message or page.
  let quote = '';
  let quoteAuthor = '';
  const card = m.decision_id ? decisions.get(m.decision_id) : undefined;
  if (mine && m.decision_id && m.reply_to?.message_id === m.decision_id) {
    quote = m.reply_to.text;
    quoteAuthor = m.reply_to.author;
  } else if (mine && card?.status === 'replied') {
    quote = card.title;
    quoteAuthor = names.get(card.bot_id) ?? 'Agent';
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
  if (m.kind === 'decision' && card) return message(m.id, 'decision', false, at, '', { ...base, card: cardOf(card, decisions), quiet: true });
  if (artifact) return message(m.id, 'artifact', mine, at, artifact.preview, { ...base, title: artifact.title });
  if (m.kind === 'document') return message(m.id, 'document', false, at, '', { ...base, title: m.text.trim() || 'Library page', detail: m.document_id ?? '' });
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
  // The tap answer of a card is quiet; words that answer it are talk.
  return message(m.id, 'text', mine, at, m.text, {
    ...base, reads: mine && m.kind === 'text' && !m.decision_id, quiet: mine && !!m.decision_id && card?.status !== 'replied',
    fixed: m.kind !== 'text' || (m.role !== 'user' && m.role !== 'assistant'),
  });
};

const fromSnapshot = (snap: Snapshot): State => {
  const server = parse(snap.server_time);
  const rel = (iso: string): number => parse(iso) - server;
  // An archived chat shows too: Idle has it among the others, as ChatList.all of the Swift app has it since the person
  // merged Idle and Archived. A message of the person brings it back on the Mac.
  // A name that the person gave shows until the Mac has it (`nameChat`).
  for (const [id, to] of renames) {
    const b = snap.bots.find((x) => x.id === id);
    if (!b || (b.chat_of ? b.chat_title : b.name) === to) renames.delete(id);
  }
  const bots = snap.bots.map((b) => {
    const to = renames.get(b.id);
    return to === undefined ? b : b.chat_of ? { ...b, chat_title: to } : { ...b, name: to };
  });
  // A chat belongs to the agent that `chat_of` names; a chat of an older Mac without it, to the project of its profile.
  const agentById = new Map(bots.filter((b) => !b.chat_of).map((b) => [b.id, b]));
  const projectOf = new Map(bots.filter((b) => b.project === true && !b.archived).map((b) => [b.profile, b]));
  newChats.clear();
  projectKeys.clear();
  const artifacts = new Map(snap.artifacts.map((a) => [a.id, a]));
  decisions.clear();
  for (const d of snap.decisions) decisions.set(d.id, d);
  unsearched.clear();
  for (const m of snap.messages) if (m.kind !== 'text' || m.streaming) unsearched.add(m.id);
  // An answer that went, a dismissal and a failure end once the Mac no longer has the card pending.
  for (const [ref, holding] of answers) if (holding.sending && decisions.get(ref)?.status !== 'pending') answers.delete(ref);
  for (const ref of dismissed) if (decisions.get(ref)?.status !== 'pending') dismissed.delete(ref);
  for (const ref of failures.keys()) if (decisions.get(ref)?.status !== 'pending') failures.delete(ref);
  for (const ref of replied) if (decisions.get(ref)?.status !== 'pending') replied.delete(ref);
  const byBot = new Map<string, LvMessage[]>();
  for (const m of snap.messages) {
    const list = byBot.get(m.bot_id);
    if (list) list.push(m);
    else byBot.set(m.bot_id, [m]);
  }
  const bySent = (a: LvMessage, b: LvMessage): number =>
    (a.created_at < b.created_at ? -1 : a.created_at > b.created_at ? 1 : a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
  // A message of the main agent to another agent names the task of that agent: its conversation and title.
  const taskById = new Map(snap.tasks.map((task) => [task.id, task]));
  const botById = new Map(bots.map((b) => [b.id, b]));
  const handoffOf = (m: LvMessage): { id: string; title: string } | null => {
    const to = (m.recipient_bot_ids ?? []).filter((id) => id !== m.bot_id);
    if (m.sender_bot_id !== m.bot_id || to.length === 0) return null;
    const task = m.task_id ? taskById.get(m.task_id) : undefined;
    const conversation = task ? chatOf(task) : to[0];
    const target = botById.get(conversation);
    return { id: conversation, title: said(target?.chat_title) || said(task?.title) || target?.name || 'A conversation' };
  };
  const chats = new Map<string, ChatState>();
  const projects: Project[] = [];
  const waits: Wait[] = [];
  const names = new Map(bots.map((b) => [b.id, b.name]));
  if (dropped.size > 0) {
    const kept = new Set(snap.messages.map((m) => m.id));
    for (const id of dropped) if (!kept.has(id)) dropped.delete(id);
  }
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
    const project = !bot.chat_of ? bot : agentById.get(bot.chat_of) ?? projectOf.get(bot.profile) ?? bot;
    const agent = agentName(project);
    const letter = letterOf(bot.avatar || project.avatar, agent);
    if (!bot.chat_of && !bot.archived) projects.push({ id: bot.id, name: agent, letter, face: toneOf(bot.id, mainId) });
    if (!bot.chat_of && !bot.archived && (bot.chats === true || (bot.chats === undefined && bot.project === true))) newChats.add(bot.id);
    if (!bot.chat_of && !bot.archived && bot.coconut !== true && typeof bot.project_key === 'string' && bot.project_key !== '') projectKeys.set(bot.id, bot.project_key);
    // The messages that wait for the next turn stay in the chat as bubbles (Delivered), and the ones that the person
    // deleted go at once.
    const queue = heldOf(queues, bot.id);
    for (const h of queue) everHeld.set(h.id, h.task);
    const own = (byBot.get(bot.id) ?? []).filter((m) => !dropped.has(m.id));
    const messages = visible(own.sort(bySent), artifacts).map((m) => rowOfMessage(m, rel(m.created_at), artifacts, names, bot.coconut === true ? handoffOf : undefined));
    // What this phone sends to the chat and the Mac does not show yet.
    const sends = (outgoing.get(bot.id) ?? []).filter((send) => !shows(snap, bot.id, send) && !(send.went && ++send.states > 2));
    if (sends.length > 0) outgoing.set(bot.id, sends);
    else outgoing.delete(bot.id);
    for (const send of sends) for (const row of send.rows) messages.push({ ...row, at: row.at - server });
    // A chat that nobody wrote in shows nowhere (AgentChats.isBlank), but an agent's own and a starred chat always show. An
    // archived one shows only under Deleted chats of You.
    // A card and its tap answer count only in Inbox: they make no row and no unread of the chat.
    // The messages after the read mark (all of them for a chat never read; none known when the mark is older than them).
    const mark = messages.findIndex((m) => m.id === bot.last_read_message_id);
    const after = !bot.last_read_message_id ? messages : mark < 0 ? [] : messages.slice(mark + 1);
    const unread = Math.max(0, bot.unread_count - after.filter((m) => m.quiet && !m.mine).length);
    if (messages.every((m) => m.quiet) && queue.length === 0 && unread === 0 && bot.status === 'idle' && !bot.pinned && !!bot.chat_of) continue;
    // A further chat of an agent has a title of its own, which the list names after the agent (Bot.listName).
    const label = bot.chat_of ? said(bot.chat_title) || UNTITLED : agentName(bot);
    chats.set(bot.id, {
      id: bot.id, kind: 'agent', project: project.id, projectName: agent, title: bot.chat_of ? `${agent} · ${label}` : label, label,
      letter, face: toneOf(project.id, mainId), messages, run: null, unread, readMark: bot.last_read_message_id ?? '',
      archived: bot.archived, muted: bot.notifications === false, queue, coconut: bot.coconut === true, pinned: bot.pinned === true,
      renamable: bot.coconut !== true && (!!bot.chat_of || bot.project_key !== 'personal'),
    });
  }
  running.clear();
  for (const task of snap.tasks) {
    const chat = chats.get(task.bot_id);
    if (!chat) continue;
    if (task.status === 'working') {
      running.set(chat.id, task.id);
      // The newest step that the Mac reported: what the agent does now, and since when (AppStore.runningPhase).
      chat.run = {
        startedAt: rel(task.phase_started_at ?? task.created_at), turnAt: rel(task.turn_started_at ?? task.phase_started_at ?? task.created_at),
        phase: (task.phase && PHASES[task.phase]) || PHASES.working, detail: task.phase_detail ?? '',
      };
    }
  }
  const directs = liveTeams.flatMap((t) => t.directs);
  for (const kept of archivedThreads.values()) if (!directs.some((d) => d.id === kept.id && d.messages.length > 0)) directs.push(kept);
  for (const d of directs) {
    const label = d.title || d.name;
    outgoing.set(d.id, (outgoing.get(d.id) ?? []).filter((o) => !o.went || !d.messages.some((m) => m.id === o.id)));
    // A team agent of another Mac works while its typing sign shows. The sign names the agent, not one conversation, so
    // the line shows in each conversation of it whose newest message is the person's, timed from that message.
    const newest = [...d.messages].sort((a, b) => b.first - a.first)[0];
    const run = d.typing && newest?.this_mac ? { startedAt: rel(newest.created_at), phase: PHASES.working, detail: '' } : null;
    chats.set(d.id, named({
      id: d.id, kind: 'direct', project: '', projectName: d.name, title: label, label, letter: letterOf('', d.name),
      face: PERSON_TONE, run, unread: d.unread, readMark: '', queue: [], coconut: false,
      messages: [...[...d.messages].sort((a, b) => a.first - b.first).flatMap((m) => directRows(d, m, rel(m.created_at))),
        ...(outgoing.get(d.id) ?? []).flatMap((o) => o.rows.map((row) => ({ ...row, at: row.at - server })))],
      archived: archivedThreads.has(d.id), bot: d.other, thread: d.thread,
    }));
  }
  // A card waits in the chat that it names. A phone of a team-only Mac has no agent of that Mac: the card of a team
  // agent names the direct chat with it (team_phone_cards.py), so the cards come after the direct chats.
  for (const d of snap.decisions) {
    if (d.status === 'pending' && !dismissed.has(d.id) && chats.has(d.bot_id)) {
      waits.push({ ref: d.id, chat: d.bot_id, at: rel(d.created_at), later: d.inbox_deferred_at ? parse(d.inbox_deferred_at) : 0 });
    }
  }
  return { zero: server, chats, projects, waits, teamName: liveTeams[0]?.name ?? '', counter: 0, mainId };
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
  latest = null;
  cached = false;
  macCatalog = null;
  macModels.clear();
  outgoing.clear();
  unsent.clear();
  pageList = [];
  pageListOpens = -1;
  liveTeams = [];
  teamsRead = false;
  directFiles.clear();
  directPaths.clear();
  kept.clear();
  unloadable.clear();
  teamOnlyMac = false;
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
// Each update of the Mac that says the business changed (GitHub or the support mail): Grow, Support and Ship read again.
let businessChanged = 0;
let lastError = '';
// Whether the last error only says that a socket ended after its round read the Mac: no fault that the screens show.
let quiet = false;
// The Mac's state as it came, with every update since merged in: what the screens show, and where the next read of
// updates starts (its cursor). It outlives a round, so a new socket asks only for what changed meanwhile.
let latest: Snapshot | null = null;
// The round that read the Mac once: its next reads wait on the Mac for a change.
let polled = '';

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
    out['Idempotency-Key'] = crypto.randomUUID();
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
// The code of a refusal that the phone acts on, such as `team_only` from a Mac that runs Coconut for a team only.
const codeOf = (reply: Reply): string => {
  try {
    const code = (JSON.parse(text(reply.body)) as { code?: unknown }).code;
    return typeof code === 'string' ? code : '';
  } catch {
    return '';
  }
};

// Whether the session of the open socket takes requests.
const connected = (): boolean => tunnel !== null && !tunnel.session.broken && conn !== null && conn.ended === '' && tunnelKey === conn.key;
// How long a write waits for the connection, and how often it looks.
const CONNECT_WAIT = 25000;
const CONNECT_LOOK = 250;

// A write to the Mac on the open connection: a value as JSON, or the bytes of a JSON body made already. It returns the
// answer's JSON, or throws the Mac's reason. A write that comes while there is no connection (a round ended, and the
// next one connects) waits for the next one, as the Swift app sends a request again on a new socket (APIClient), and
// says why the Mac cannot be reached only when none comes.
const write = async (method: string, path: string, body: unknown): Promise<unknown> => {
  for (let waited = 0; !connected(); waited += CONNECT_LOOK) {
    if (waited >= CONNECT_WAIT) throw new Error(lastError || 'Your Mac is not connected.');
    await new Promise<void>((resolve) => setTimeout(resolve, CONNECT_LOOK));
  }
  const t = tunnel as Tunnel;
  const bytes = body instanceof Uint8Array ? body : utf8(JSON.stringify(body ?? {}));
  const reply = await t.request(method, path, headers(method), bytes);
  if (reply.status < 200 || reply.status >= 300) throw Object.assign(new Error(failureOf(reply)), { status: reply.status, code: codeOf(reply) });
  return reply.body.length > 0 ? JSON.parse(text(reply.body)) : {};
};

// MARK: The queue on the Mac

// A queued message of a chat, as the screens read it now.
const queuedIn = (chatId: string, id: string): { chat: ChatState | undefined; held: Held | undefined } => {
  const chat = ensure().chats.get(chatId);
  return { chat, held: chat?.queue.find((h) => h.id === id) };
};
// A message that the person can edit or delete: one that no turn has yet.
const changes = (h: Held): boolean => h.state === 'queued' && h.task !== '';
// A change of the queue of a task on the Mac (message_queue.py), which answers with the task: the chat shows its queue
// at once, before the next state of the Mac brings it. The Mac's state changes in place, as a new one would drop the
// page of updates on its way (`sync`), and the chat's other rows stay as they are until that page. A change that the
// Mac refuses answers false, and the queue shows as it was.
const changeQueue = async (chatId: string, taskId: string, method: string, path: string, body: unknown): Promise<boolean> => {
  let task: LvTask;
  try {
    task = (await write(method, `/v1/tasks/${taskId}/queue/${path}`, body)) as LvTask;
  } catch {
    return false;
  }
  const tasks = latest?.tasks ?? [];
  const known = tasks.find((t) => t.id === taskId);
  if (known) known.queued_messages = task.queued_messages ?? null;
  const chat = liveState?.chats.get(chatId);
  if (chat) chat.queue = known ? heldOf(tasks, chatId) : [...chat.queue.filter((h) => h.task !== taskId), ...heldOf([task], chatId)];
  return true;
};

// A queued message leaves the chat with the rows of its files at once, so it does not show in the chat for a moment
// (AppStore.removeQueued), and comes back if the Mac keeps it.
const dropQueued = async (chatId: string, held: Held): Promise<boolean> => {
  const files = new Set(held.files);
  const gone = [held.id, ...(latest?.messages ?? []).filter((m) => m.task_id === held.task && m.role === 'user' && m.kind === 'artifact'
    && m.artifact_id !== null && files.has(m.artifact_id)).map((m) => m.id)];
  for (const id of gone) dropped.add(id);
  const ok = await changeQueue(chatId, held.task, 'DELETE', held.id, {});
  if (!ok) for (const id of gone) dropped.delete(id);
  return ok;
};

// MARK: Attachments

// The largest file that the Mac takes (`_attachment` in backend/coconut/service.py, FileRules.largest), and the longest
// side of a photo that goes as it is (FileFit.longestSide).
const LARGEST = 4 * 1024 * 1024;
const LONGEST_SIDE = 2400;
const SIZE_TEXT = 'Choose a file between 1 byte and 4 MB.';
const CANNOT_SEND = 'This file cannot be sent.';
// `_validate_attachments`: a message takes at most 20 files.
const MOST_FILES = 20;
// A message of a chat with a team agent takes at most 4 files (MAX_FILES in backend/coconut/team_store.py).
const TEAM_FILES = 4;
// The most files that one message of a chat takes: a chat with a team agent takes them only when its Mac says so
// (`direct_files`), at most TEAM_FILES.
const fileLimit = (chatId: string, kind: string, live: boolean): number =>
  kind !== 'direct' || !live ? MOST_FILES : directOf(chatId)?.files === true ? TEAM_FILES : 0;
// What one answer may send on a socket in all its turns: 1 MiB (Exact, LLP 1016.000 D7, `socket answer exceeds 1 MiB`).
// A message and its files go in one answer (`sendMessage`), so they share it: the files of a message can take about
// 750 KB, as base64 in frames of the tunnel, and a photo becomes a JPEG that fits what is left. Sending files in parts
// over more answers would lift this.
const ANSWER_BYTES = 1024 * 1024;
// What a request costs besides its body: the head with its headers, the end, and room to spare; and what the answer
// keeps aside besides.
const REQUEST_BYTES = 2048;
const SPARE_BYTES = 16 * 1024;
// What a body of `size` bytes costs in frames of the tunnel (a header of 6 bytes and a tag of 16 for each).
const bodyBytes = (size: number): number => size + Math.ceil(size / MAX_PAYLOAD) * 22;
// What the file of `size` bytes named `name` costs as an upload, and the largest file that `room` takes.
const uploadBytes = (name: string, size: number): number => REQUEST_BYTES + bodyBytes(utf8(name).length * 2 + 128 + Math.ceil(size / 3) * 4);
const roomFor = (name: string, room: number): number => Math.floor(((room - uploadBytes(name, 0)) * 3) / 4 * (MAX_PAYLOAD / (MAX_PAYLOAD + 22)));
const TOO_MUCH = 'The files of one message can take about 750 KB in this app.';

// A file of the pickers, as `change` gives it (`Picked`): `width` and `height` are null when the picker did not read them.
interface PickedFile { path: string; name: string; type: string; size: number; width: number | null; height: number | null }

// FileFit.jpegName: a photo that becomes a JPEG takes the extension .jpg.
const jpegName = (name: string): string => `${name.replace(/\.[^./]*$/, '') || 'Photo'}.jpg`;

// The file as it goes to the Mac (FileFit.outcome of an agent chat, which keeps the metadata of a photo), within the
// `room` that the message leaves it: a file of the file picker as it is, from 1 byte to 4 MB. A photo of the library goes
// as it is when it fits 2400 pixels and the room and is no HEIC or HEIF image, and a GIF always does, because a JPEG
// loses its frames; any other photo becomes a JPEG of at most 2400 pixels that fits the room.
const fitted = async (storage: Storage, file: PickedFile, photo: boolean, n: number, room: number): Promise<{ path: string; name: string; size: number }> => {
  const type = file.type.toLowerCase();
  const heif = /^image\/hei[cf]/.test(type) || /\.hei[cf]$/i.test(file.name);
  const longest = Math.max(file.width ?? 0, file.height ?? 0);
  const fits = Math.min(LARGEST, roomFor(file.name, room));
  const keep = !photo || !type.startsWith('image/') || type === 'image/gif' || (!heif && longest <= LONGEST_SIDE && file.size <= fits);
  if (keep) {
    if (file.size < 1 || file.size > LARGEST) throw new Error(SIZE_TEXT);
    if (file.size > fits) throw new Error(TOO_MUCH);
    return { path: file.path, name: file.name, size: file.size };
  }
  const name = jpegName(file.name);
  const most = Math.min(LARGEST, roomFor(name, room));
  if (most < 16 * 1024) throw new Error(TOO_MUCH);
  try {
    await storage.fs.mkdir(UPLOADS);
  } catch (error) {
    if ((error as { code?: string }).code !== 'EEXIST') throw error;
  }
  try {
    const out = await storage.fs.compressImage(file.path, `${UPLOADS}/${n}.jpg`, { maxDimension: LONGEST_SIDE, maxBytes: most, quality: 0.8 });
    return { path: out.path, name, size: out.size };
  } catch (error) {
    const code = (error as { code?: string }).code;
    throw new Error(code === 'unfit' || code === 'too-large' ? (most < LARGEST ? TOO_MUCH : SIZE_TEXT) : CANNOT_SEND);
  }
};

const BASE64 = Uint8Array.from('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/', (c) => c.charCodeAt(0));
// What POST /v1/attachments takes (AttachmentRequest: the agent, the file name, and the bytes in base64 as
// `content_base64`): `fields`, then the bytes under `key`. The base64 goes straight into the bytes of the body, a part of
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

// The files of a message on the Mac, one upload each, in the order of the picks (AppStore.uploadAttachment): the ids
// that `post` gives back, which the message names. Each file is fitted into what the message and the files before it
// leave of the answer's bytes before any goes, so a message whose files do not fit sends none. A copy that a photo
// needed goes away after the uploads.
type Post = (fit: { path: string; name: string; size: number }, bytes: Uint8Array, file: PickedFile) => Promise<string>;
const upload = async (storage: Storage, words: string, files: PickedFile[], photos: string[], post: Post): Promise<string[]> => {
  const fits: Array<{ path: string; name: string; size: number }> = [];
  try {
    let room = ANSWER_BYTES - SPARE_BYTES - REQUEST_BYTES - bodyBytes(utf8(words).length * 2 + 512);
    for (const [n, file] of files.entries()) {
      const fit = await fitted(storage, file, photos.includes(file.path), n, room);
      fits.push(fit);
      room -= uploadBytes(fit.name, fit.size);
      if (room < 0) throw new Error(TOO_MUCH);
    }
    const ids: string[] = [];
    for (const [n, fit] of fits.entries()) {
      const bytes = new Uint8Array(await storage.fs.readFile(fit.path));
      if (bytes.length < 1 || bytes.length > LARGEST) throw new Error(SIZE_TEXT);
      const id = await post(fit, bytes, files[n]);
      if (!id) throw new Error('Your Mac did not keep the file.');
      ids.push(id);
    }
    return ids;
  } finally {
    for (const [n, fit] of fits.entries()) {
      if (fit.path !== files[n].path) await storage.fs.rm(fit.path).catch(() => undefined);
    }
  }
};

// The size of a file as the Mac writes it under the file (`preview` of an attachment).
const bytesText = (size: number): string => `${String(size).replace(/\B(?=(\d{3})+(?!\d))/g, ',')} bytes`;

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

// The models of the Mac and the model of each chat that has its own (GET /v1/state/settings, as NativeSnapshot). A read
// that fails keeps what the app had, and a later one tries again.
const readSettings = async (t: Tunnel, at: number): Promise<void> => {
  settingsAt = at;
  try {
    const reply = await t.request('GET', '/v1/state/settings', headers('GET', { 'Accept-Encoding': 'gzip' }));
    if (reply.status !== 200) return;
    const settings = (await jsonOf(reply)) as { bots: Array<{ id: string; model_override: Selection | null; effective_model: Selection | null }>; model_catalog: Catalog | null; notifications?: NotifySettings | null };
    if (settings.model_catalog) macCatalog = settings.model_catalog;
    macNotify = settings.notifications ?? null;
    macModels.clear();
    for (const bot of settings.bots) if (bot.model_override) macModels.set(bot.id, bot.effective_model ?? bot.model_override);
    version += 1;
  } catch {
    // Kept as it was.
  }
};

// MARK: The cache

// The last state of the Mac on the phone (SQLite, as the Swift app keeps snapshot.json), so a launch shows the chats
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
    const value = JSON.stringify(snap);
    await pause();
    await withCache(storage, (db) => db.transaction([
      { sql: 'DELETE FROM snapshot WHERE route != ?', params: [route] },
      { sql: 'INSERT INTO snapshot (route, state) VALUES (?, ?) ON CONFLICT(route) DO UPDATE SET state = excluded.state', params: [route, value] },
    ]));
  } catch {
    // Kept as it was.
  }
};

// The answer of `sync` for the round of `key`. A round whose session read the Mac and then ended gives way to the next
// one soon (`quick`), so a connection that drops comes back within seconds; a round that never reached the Mac waits
// the longer time of `retrying`.
const status = (key = ''): Live => ({ version, pairs, error: lastError, quick: key !== '' && polled === key, pages: pagesChanged, business: businessChanged });

const none: Project = { id: '', name: '', letter: '', face: 0 };
const idle: Turn = { running: false, startedAt: 0, stepAt: 0, phase: '', writing: false, detail: '', model: '' };
const emptyChat: Chat = {
  id: '', kind: 'agent', title: '', project: '', letter: '', face: 0, messages: [], turn: idle, toolbar: false, live: false, missing: 0, muted: false, canDelete: false, canRename: false, waiting: '',
  heard: '', heardAt: 0, files: 0,
};
const rowDefaults: Message = {
  id: '', kind: 'text', mine: false, author: '', at: 0, title: '', body: '', detail: '', failed: false, startsDay: false, stamped: false, follows: false, newLine: false, sender: '',
  quote: '', quoteAuthor: '', photos: [], card: [], receipt: '', held: false, reactions: [], chosen: [], react: false, paras: [], bubbles: [],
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
    const kind = p.kind === 'item' ? 'list' : FENCE.test(p.text) ? 'code' : 'text';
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
  const add = (kind: string, level: number, mark: string, text: string): void => {
    const last = out[out.length - 1];
    const space = !last ? 0 : kind === 'item' && last.kind === 'item' && !blank ? 3 : 7;
    out.push({ key: `${out.length}`, kind, level, mark, text, space, runs: strongRuns(text) });
    blank = false;
  };
  const flush = (): void => {
    if (lines.length > 0) add('text', 0, '', lines.join('\n'));
    lines = [];
  };
  for (const line of body.replace(/\r\n?/g, '\n').split('\n')) {
    if (code) {
      code.push(line);
      if (FENCE.test(line)) {
        add('text', 0, '', code.join('\n'));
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
      if (blank) flush();
      levels = [];
      if (/^#{1,6}\s/.test(line)) {
        flush();
        add('text', 0, '', line);
      } else {
        lines.push(line);
      }
    }
  }
  if (code) add('text', 0, '', code.join('\n'));
  flush();
  if (parasKept.size > 500) parasKept.clear();
  parasKept.set(body, out);
  return out;
};

const reactionsOf = (m: Msg): string[] => {
  const mine = reacted.get(m.id);
  if (mine && mine.join() === m.reactions.join()) reacted.delete(m.id);
  return mine ?? m.reactions;
};

// The reactions of a message (MessageReactions): the person's own, as the Swift app offers them on a saved message of a
// chat with an agent, Thumbs up and Thumbs down. A change shows at once and stays until the Mac's state has it.
const REACTIONS = ['👍', '👎', '❤️', '😄', '🎉', '👀'];
const reacted = new Map<string, string[]>();

// The one reaction of the person on a message of a chat with a team agent (docs/team-log.md, "Reactions"): a new
// emoji replaces it, and the same emoji again takes it back (PUT <chat>/messages/<entry>/reaction, as
// AppStore.reactToTeamMessage). A tap on the reaction of another person under the bubble changes nothing.
const TEAM_REACTIONS = ['👍', '❤️', '😂', '😮', '😢', '🙏'];
const reactInDirect = async (chat: ChatState, m: Msg, emoji: string, on: boolean): Promise<{ ok: boolean; error: string }> => {
  const before = m.chosen?.[0] ?? '';
  const after = on ? emoji : before === emoji ? '' : before;
  if (!TEAM_REACTIONS.includes(emoji) || after === before) return { ok: true, error: '' };
  if (!useLive) {
    const all = [...m.reactions.filter((e) => e !== before), after];
    Object.assign(m, { reactions: TEAM_REACTIONS.filter((e) => all.includes(e)), chosen: after === '' ? [] : [after] });
    return { ok: true, error: '' };
  }
  const direct = directOf(chat.id);
  const entry = encodeURIComponent(m.entry ?? '');
  if (!direct || entry === '') return { ok: false, error: '' };
  const base = `/v1/team/rooms/${encodeURIComponent(direct.room)}/directs/${encodeURIComponent(direct.other)}`;
  try {
    const answer = (await write('PUT', `${base}/messages/${entry}/reaction`, { emoji: after })) as { message?: { reactions?: LvReaction[] | null } };
    const views = answer.message?.reactions ?? [];
    Object.assign(m, reactionView(views));
    // The next read of the state builds the chat again from what the Mac sent.
    const source = direct.messages.find((x) => x.id === m.entry);
    if (source) source.reactions = views;
    return { ok: true, error: '' };
  } catch (error) {
    return { ok: false, error: (error as Error).message || 'The reaction was not confirmed. Try again.' };
  }
};

const failed = (error: unknown): string => (error instanceof Error ? error.message : String(error));

// The model and the effort of every chat. A Mac that refuses says why in the chat: for example a Personal budget that
// holds the model.
const choose = async (catalog: Catalog, chatId: string, selection: Selection): Promise<{ ok: boolean }> => {
  const resolved: Selection = { ...selection, reasoning_effort: selection.reasoning_effort ?? entryOf(catalog, selection)?.default_reasoning_effort ?? null };
  if (!useLive) {
    catalog.default = resolved;
    return { ok: true };
  }
  try {
    const answer = (await write('PUT', '/v1/settings/model', selection)) as { model_catalog?: Catalog };
    macCatalog = answer.model_catalog ?? { ...catalog, default: resolved };
    return { ok: true };
  } catch (error) {
    const s = ensure();
    const chat = s.chats.get(chatId);
    if (chat) {
      s.counter += 1;
      const at = newest(chat);
      chat.messages = [...chat.messages, message(`${chat.id}-f${s.counter}`, 'activity', false, Number.isFinite(at) ? at : 0, `The model did not change: ${failed(error)}`)];
    }
    return { ok: false };
  }
};

// MARK: The chat's cards and photos

// The read mark that each chat opened with (UnreadMark): the view counts its openings, and the first source that a new
// opening asks (the chat or its read) takes the mark before the read clears the count.
const newLines = new Map<string, string>();
const opening = new Map<string, number>();
const markOf = (chat: ChatState, opened: number): void => {
  if (opening.get(chat.id) === opened) return;
  opening.set(chat.id, opened);
  newLines.set(chat.id, chat.unread > 0 ? chat.readMark : '');
};

// Whether words may choose an option, or only a tap on the card. It mirrors the follow-up rule of the Mac
// (decision_inbox.py, answer of a reply): a native approval takes only "no" from words; an approval of a card with
// pictures, of a draft, or of a decision that is not a question needs the tap; and so does a task for the person's agent.
const typedOk = (c: CardData, o: Opt): boolean => !(
  (o.task ?? '') !== ''
  || (c.kind === 'native_approval' && o.answer !== 'reject')
  || (o.answer === 'approve' && (c.previews.length > 0 || c.draft !== null || (c.kind ?? 'question') !== 'question')));
// A card as the chat shows it, with the answer that the phone holds for it.
const cardView = (c: CardData): Card => {
  const holding = answers.get(c.ref);
  const gone = dismissed.has(c.ref) || c.status === 'dismissed';
  const open = c.status === 'pending' && !c.refreshing && !gone;
  const receipt = receiptOf(c, gone, holding?.sending ? holding.label : '');
  const previews = c.previews.map(photoOf);
  return {
    ref: c.ref, title: c.title, sources: c.sources, diff: c.diff, context: c.context, risk: c.risk, reason: c.reason, stale: c.stale, previews,
    previewsReady: previews.every((p) => p.state === 'ready'), drafts: c.draft ? [c.draft] : [],
    options: c.options.map((o) => ({ id: o.id, label: o.label, explanation: o.explanation, recommended: o.recommended, risk: o.risk, reason: o.reason, approve: o.answer === 'approve',
      task: o.task ?? '', typed: typedOk(c, o) })),
    pending: open, refreshing: c.refreshing && !gone, dismissible: open && !holding, chosen: holding?.option ?? '', chosenLabel: holding?.label ?? '',
    waiting: !!holding && !holding.sending, sending: !!holding?.sending, receipt: receipt.label, mark: receipt.mark, dim: receipt.dim, note: receipt.note,
    outcome: c.status === 'failed' ? c.outcome : '', earlier: c.earlier, revised: c.revised, error: failures.get(c.ref) ?? '',
    revision: c.revision,
  };
};

// The card of `ref` in the state that the screens read, its chat, and the row of the chat that shows it.
const cardIn = (s: State, ref: string): { chat: ChatState; card: CardData; row: string } | null => {
  for (const chat of s.chats.values()) {
    for (const m of chat.messages) if (m.card?.ref === ref) return { chat, card: m.card, row: m.id };
  }
  return null;
};

// The question of a card of a team agent, by the words that the Mac gives the card ("<agent> asks you in <team>.") and
// its title: the newest question of that agent in its direct conversations, and the original conversation of the
// agent. None for another card, or on a Mac that does not mark the questions (no `card` on its messages): Reply in
// chat then opens the card's own chat, as before.
const ASKS = /^(.+?) asks you in /;
const askerOf = (s: State, card: CardData): { chat: string; entry: string } | null => {
  const name = ASKS.exec(card.context.join('\n'))?.[1];
  if (!name) return null;
  let found: { chat: string; entry: string; at: number } | null = null;
  for (const c of s.chats.values()) {
    if (c.kind !== 'direct' || !c.id.startsWith('dm-t-') || c.projectName !== name) continue;
    for (const m of c.messages) {
      if (m.kind === 'asked' && m.title === card.title.trim() && m.entry && (!found || m.at > found.at)) found = { chat: `dm-${c.bot ?? ''}`, entry: m.entry, at: m.at };
    }
  }
  return found && s.chats.has(found.chat) ? { chat: found.chat, entry: found.entry } : null;
};
// The question that a reply to a card answers, for every reply path of a card (Inbox, Home, the new conversation): its
// direct chat and the entry of the question. On a Mac for a team only the card is the question itself
// (team_phone_cards.py): its `bot_id` is the direct chat and its ID the entry, also when the question is older than the
// messages that the phone holds. Else the card names a team agent, and its title finds the question (askerOf).
const questionOf = (s: State, ref: string, card: CardData | null): { chat: string; entry: string } | null => {
  const chat = decisions.get(ref)?.bot_id ?? cardIn(s, ref)?.chat.id ?? '';
  if (s.chats.get(chat)?.kind === 'direct') return { chat, entry: ref };
  return card ? askerOf(s, card) : null;
};

// MARK: Inbox

// The last swipe of Inbox, which Undo takes back while the Mac keeps it open: its card, `later` or `dismiss`, the id
// that the Mac gave it, the revision of the card, and when the card was kept for later before it.
let lastSwipe: { ref: string; action: string; swipeId: string; revision: number; later: number } | null = null;
// A card kept for later on this phone goes after every card that the Mac had kept: the Mac's times are from 1970.
let keptCount = 0;
const keptAt = (): number => {
  keptCount += 1;
  return 1e15 + keptCount;
};
// The cards that the person answered in words, which leave Inbox before the Mac's next state shows them answered.
const replied = new Set<string>();

// The cards that wait, as Inbox shows them: the oldest first, then those kept for later. A card whose message the
// phone does not hold comes from the Mac's decision. A card that its agent refreshes, or that the person dismissed or
// answered in words, does not show; a choice that waits for its Undo or goes to the Mac keeps its card.
const inboxItems = (s: State, zero: number): InboxItem[] => {
  const rows: Array<{ item: InboxItem; at: number; later: number }> = [];
  for (const w of s.waits) {
    if (dismissed.has(w.ref) || replied.has(w.ref)) continue;
    const where = cardIn(s, w.ref);
    const mac = decisions.get(w.ref);
    const data = where?.card ?? (mac ? cardOf(mac, decisions) : null);
    if (!data) continue;
    const card = cardView(data);
    if (!card.pending && !card.waiting && !card.sending) continue;
    const chat = where?.chat ?? s.chats.get(w.chat);
    rows.push({
      item: {
        ref: w.ref, chat: chat?.id ?? w.chat, row: where?.row ?? '', agent: chat?.projectName ?? 'Agent', letter: chat?.letter ?? 'A',
        face: chat?.face ?? 0, card, later: w.later > 0, asker: questionOf(s, w.ref, data)?.chat ?? '', at: zero + w.at,
      },
      at: w.at, later: w.later,
    });
  }
  return rows.sort((a, b) => Number(a.later > 0) - Number(b.later > 0) || (a.later > 0 ? a.later - b.later : a.at - b.at)).map((r) => r.item);
};

// The files of the Mac that the photos of a chat and the previews of its cards show, the newest first.
const filesOf = (chat: ChatState): string[] => {
  const files: string[] = [];
  for (let i = chat.messages.length - 1; i >= 0; i--) {
    const m = chat.messages[i];
    for (const p of [...m.photos, ...(m.card?.previews ?? [])]) if (p.file !== '' && !files.includes(p.file)) files.push(p.file);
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

// The bytes of a file of the Mac (GET /v1/artifacts/<id>/content), which come as they are, not as JSON.
const download = async (path: string): Promise<Uint8Array> => {
  if (!connected()) throw new Error(lastError || 'Your Mac is not connected.');
  const reply = await (tunnel as Tunnel).request('GET', path, headers('GET'));
  if (reply.status !== 200) throw new Error(failureOf(reply));
  return reply.body;
};

// One photo from the Mac into the phone's copies. A connection that ends leaves it missing, so a later answer tries
// again; a file that the Mac refuses or that is no image the phone reads shows that it did not load.
const fetchPhoto = async (storage: Storage, file: string): Promise<void> => {
  let bytes: Uint8Array;
  try {
    bytes = await download(directPaths.get(file) ?? `/v1/artifacts/${file}/content`);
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

// MARK: The search

// The search of Home (OmniSearch): at most 8 chats, 3 cards and 20 messages, for the first 200 characters of the field.
const CHAT_LIMIT = 8;
const CARD_LIMIT = 3;
const MESSAGE_LIMIT = 20;
const QUERY_LIMIT = 200;
// The characters of messages that a search reads in one turn of its answer, where a character of a text beyond ASCII
// counts FOLD_COST, since such a text folds with three normalizations. The harness refuses a turn over 100 ms of its own time,
// and a search reads every message that the phone holds, so a search in one turn overran on a phone, kept no answer and
// left Home blank (#599).
const SEARCH_TURN = 200000;
const FOLD_COST = 8;

// A text of ASCII alone.
const ASCII = /^[\x00-\x7f]*$/;
// What a text costs a search to read and fold (SEARCH_TURN).
const costOf = (text: string): number => (ASCII.test(text) ? text.length : text.length * FOLD_COST);

// A text as the search compares it (OmniSearch.matching): without case, accents or width, so Ａ, á and a match. Greek
// has one sigma. ASCII has nothing to fold but its case, so it skips the normalizations, which cost the most on the harness.
const fold = (text: string): string => (ASCII.test(text) ? text.toLowerCase()
  : text.replace(/[\uff00-\uffef]/g, (c) => c.normalize('NFKC')).normalize('NFD').replace(/\p{Mn}/gu, '').normalize('NFC')
    .toLowerCase().replace(/ς/g, 'σ'));
// The fold of each character beyond ASCII that a search met: a text in another script folds each of its characters once.
const charFolds = new Map<string, string>();
const foldChar = (c: string): string => {
  // An ASCII character folds to its lower case, one unit for one.
  if (c.charCodeAt(0) < 0x80) return c.toLowerCase();
  const kept = charFolds.get(c);
  if (kept !== undefined) return kept;
  const f = fold(c);
  charFolds.set(c, f);
  return f;
};
// The fold of a text one character at a time: `from` and `to` are the place in the text, in code points, of the
// character of each unit of `folded`, so a match in the fold marks the words of the text. A mark that folds away goes
// with the character before it.
const foldOf = (text: string): { folded: string; from: number[]; to: number[] } => {
  let folded = '';
  const from: number[] = [];
  const to: number[] = [];
  let i = 0;
  for (const c of text) {
    const f = foldChar(c);
    i += 1;
    if (f === '' && to.length > 0) to[to.length - 1] = i;
    for (let k = 0; k < f.length; k++) {
      from.push(i - 1);
      to.push(i);
    }
    folded += f;
  }
  return { folded, from, to };
};
// The fold of each message, kept while the message is: every key in the field reads them all.
const folds = new WeakMap<Msg, string>();
const foldedBody = (m: Msg): string => {
  const kept = folds.get(m);
  if (kept !== undefined) return kept;
  const f = fold(m.body);
  folds.set(m, f);
  return f;
};

// The words of a search (OmniSearch.words): a name or a message matches when it has each of them.
const wordsOf = (query: string): string[] => fold(Array.from(query).slice(0, QUERY_LIMIT).join('')).split(/\s+/).filter((w) => w !== '');

// How well a name matches (OmniSearch.rank): 0 when it starts with the search, 1 when each word starts a word of the
// name, 2 when the words are inside it. Null when a word is missing.
const rankOf = (name: string, words: string[]): number | null => {
  const folded = fold(name);
  if (words.length === 0 || !words.every((w) => folded.includes(w))) return null;
  if (folded.startsWith(words.join(' '))) return 0;
  const parts = folded.split(/[^\p{L}\p{N}\p{M}]+/u);
  return words.every((w) => parts.some((p) => p.startsWith(w))) ? 1 : 2;
};

// A text on one line without the marks of Markdown (OmniSearch.plain): a link shows its words, and no star, underscore,
// backtick, heading mark or bullet stays.
const plain = (text: string): string => text
  .replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1')
  .replace(/^\s*(#{1,6}|[-*+>]|\d+\.)\s+/gm, '')
  .replaceAll('**', '').replaceAll('__', '').replaceAll('`', '')
  .split(/\s+/).filter((w) => w !== '').join(' ');

const isSpace = (c: string): boolean => /\s/.test(c);
// Where the first match of a word is in a text, in code points, or null. ASCII has one code point to a unit and folds
// one for one, so its lower case gives the place; any other text folds a character at a time (foldOf).
const placeOf = (text: string, word: string): { lower: number; upper: number } | null => {
  if (ASCII.test(text)) {
    const at = text.toLowerCase().indexOf(word);
    return at < 0 ? null : { lower: at, upper: at + word.length };
  }
  const f = foldOf(text);
  const at = f.folded.indexOf(word);
  return at < 0 ? null : { lower: f.from[at], upper: f.to[at + word.length - 1] };
};
// The words around the first match (OmniSearch.snippet): 40 characters before it and 160 after, cut at a space, with
// "…" where the text goes on.
const snippetOf = (text: string, word: string): string => {
  const chars = Array.from(text);
  const place = placeOf(text, word);
  if (!place) return plain(chars.slice(0, 200).join(''));
  const { lower, upper } = place;
  let start = Math.max(lower - 40, 0);
  let end = Math.min(upper + 160, chars.length);
  if (start > 0) {
    const space = chars.slice(start, lower).findIndex(isSpace);
    if (space >= 0) start += space + 1;
  }
  if (end < chars.length) {
    for (let i = end - 1; i >= upper; i--) {
      if (!isSpace(chars[i])) continue;
      end = i;
      break;
    }
  }
  return (start > 0 ? '…' : '') + plain(chars.slice(start, end).join('')) + (end < chars.length ? '…' : '');
};

// A line in runs, each word of the search a hit, which the row shows in bold in the colour of the text
// (OmniSearch.highlighted).
const runsOf = (text: string, words: string[]): Span[] => {
  const chars = Array.from(text);
  const f = foldOf(text);
  const hit = chars.map(() => false);
  for (const word of words) {
    for (let at = f.folded.indexOf(word); at >= 0; at = f.folded.indexOf(word, at + word.length)) {
      for (let i = f.from[at]; i < f.to[at + word.length - 1]; i++) hit[i] = true;
    }
  }
  const runs: Span[] = [];
  chars.forEach((c, i) => {
    const last = runs[runs.length - 1];
    if (last && last.hit === hit[i]) last.text += c;
    else runs.push({ text: c, hit: hit[i] });
  });
  return runs;
};

// The chats whose names have the words (OmniSearch.chats): the best match first, an archived chat after the others,
// then the newest.
const chatsFound = (s: State, zero: number, words: string[]): Row[] => {
  const ranked: Array<{ row: Row; rank: number; archived: boolean }> = [];
  for (const chat of s.chats.values()) {
    const rank = rankOf(chat.title, words);
    if (rank !== null) ranked.push({ row: rowOf(s, chat, zero), rank, archived: chat.archived === true });
  }
  return ranked.sort((a, b) => a.rank - b.rank || Number(a.archived) - Number(b.archived) || b.row.at - a.row.at)
    .slice(0, CHAT_LIMIT).map((r) => r.row);
};

// The cards that wait whose titles have the words, the best match first, then the newest (OmniSearch.cards). A card
// that its agent refreshes does not wait (Decision.isPending). A row opens the chat that holds the card
// (AppStore.conversationBotId) at the row of the card (decisionChatRoute), and `detail` names the agent of the card
// (OmniSearch.owner).
const cardsFound = (s: State, words: string[]): FoundCard[] => {
  const ranked: Array<{ card: FoundCard; rank: number; at: number }> = [];
  for (const w of s.waits) {
    const where = cardIn(s, w.ref);
    const held = where?.card;
    const mac = decisions.get(w.ref);
    const title = held ? (held.status === 'pending' && !held.refreshing ? held.title : null)
      : mac && mac.status === 'pending' && mac.source_refreshing !== true ? mac.title : null;
    const rank = title === null || dismissed.has(w.ref) ? null : rankOf(title, words);
    if (title === null || rank === null) continue;
    const chat = where?.chat.id ?? w.chat;
    ranked.push({ card: { id: w.ref, chat, title, detail: s.chats.get(w.chat)?.title ?? 'Waiting', row: where?.row ?? '' }, rank, at: w.at });
  }
  return ranked.sort((a, b) => a.rank - b.rank || b.at - a.at).slice(0, CARD_LIMIT).map((r) => r.card);
};

// A message that the search found: its chat, its time, whether the person wrote it, and its words around the match.
interface Hit { id: string; chat: string; at: number; mine: boolean; snippet: string }

// The text messages of the phone that have every word, newest first (OmniSearch.localMessages): those of the chats of
// agents, as the Swift app searches the messages of its bots. The phone can hold thousands of messages, so the search
// reads them in turns of their own (SEARCH_TURN), and a newer search lets go of it at a pause.
const localHits = async (s: State, zero: number, words: string[]): Promise<Hit[]> => {
  if (words.length === 0) return [];
  const found: Array<{ chat: string; m: Msg }> = [];
  let read = 0;
  for (const chat of s.chats.values()) {
    if (chat.kind !== 'agent') continue;
    for (const m of chat.messages) {
      if (m.kind !== 'text' || unsearched.has(m.id)) continue;
      if (words.every((w) => foldedBody(m).includes(w))) found.push({ chat: chat.id, m });
      read += costOf(m.body);
      if (read < SEARCH_TURN) continue;
      read = 0;
      await pause();
    }
  }
  // A snippet reads its whole message again.
  const hits: Hit[] = [];
  for (const { chat, m } of found.sort((a, b) => b.m.at - a.m.at).slice(0, MESSAGE_LIMIT)) {
    hits.push({ id: m.id, chat, at: zero + m.at, mine: m.mine, snippet: snippetOf(m.body, words[0]) });
    read += costOf(m.body);
    if (read < SEARCH_TURN) continue;
    read = 0;
    await pause();
  }
  return hits;
};

// The messages that the Mac finds (AppStore.searchMessages): none without a connection, or from a Mac whose service
// finds only the chats (it answers only bot_ids).
const macHits = async (query: string): Promise<Hit[]> => {
  const t = tunnel;
  if (!t || !connected()) return [];
  try {
    const q = encodeURIComponent(Array.from(query).slice(0, QUERY_LIMIT).join(''));
    const reply = await t.request('GET', `/v1/search?q=${q}`, headers('GET'));
    if (reply.status !== 200) return [];
    const answer = (await jsonOf(reply)) as { messages?: Array<{ id: string; bot_id: string; role: string; created_at: string; snippet: string }> };
    return (answer.messages ?? []).map((m) => ({ id: m.id, chat: m.bot_id, at: parse(m.created_at), mine: m.role === 'user', snippet: plain(m.snippet) }));
  } catch {
    return [];
  }
};

// The hits of the phone and of the Mac in one list, newest first (OmniSearch.merged). A hit of the Mac in a chat that
// the phone does not show stays out.
const merged = (s: State, local: Hit[], remote: Hit[]): Hit[] => {
  const seen = new Set<string>();
  const hits: Hit[] = [];
  for (const h of [...local, ...remote]) {
    if (seen.has(h.id) || s.chats.get(h.chat)?.kind !== 'agent') continue;
    seen.add(h.id);
    hits.push(h);
  }
  return hits.sort((a, b) => b.at - a.at).slice(0, MESSAGE_LIMIT);
};

// The rows of the hits: the name of the chat, "You: " before the words of the person, and whether the row above is in
// the same chat (OmniSearch.continued), whose row then leaves out the name.
const rowsOf = (s: State, hits: Hit[], words: string[]): FoundMessage[] => hits.map((h, i) => ({
  id: h.id, chat: h.chat, name: s.chats.get(h.chat)?.title ?? 'Chat', at: h.at,
  runs: runsOf((h.mine ? 'You: ' : '') + h.snippet, words), continued: i > 0 && hits[i - 1].chat === h.chat,
}));

// Each search of the Mac: one that a newer search follows within 200 ms asks nothing.
let searchSeq = 0;

// MARK: The pages of the Library

// A page of the Library list (GET /v1/documents, BotDocument), without its content.
// `team` is a page that a bot of another Mac shares; `teams` the teams this Mac shares the page with (an older Mac
// sends none, and then the page has no share items).
interface LvDocument {
  id: string; key?: string; bot_id: string; title: string; summary?: string | null; version: number; updated_at: string; pinned?: boolean | null;
  team?: { room?: string; name?: string } | null; teams?: { room: string; name: string }[] | null;
}
// The pages of the demo (BotDocument.previews), which page_index.py wrote into assets/demo/pages from Library.swift.
// Delete and a share change the demo's list for the launch, as the Swift app's demo does.
let demoPages: LvDocument[] = [
  // A page in the newest look (tiles, a chart, a table, a callout), as the one bar's Home pins it.
  { id: 'preview-week', key: 'revenue-week', bot_id: '00000000-0000-4000-8000-000000000003', title: 'Revenue this week', summary: '$95,000, up 6% on last week', version: 1, updated_at: '2026-11-30T12:00:00Z', pinned: true, teams: [] },
  { id: 'preview-revenue', key: 'revenue', bot_id: '00000000-0000-4000-8000-000000000003', title: 'Revenue by category', summary: '$95,000 this month, up 6%', version: 14, updated_at: '2026-09-08T11:00:00Z', teams: [] },
  { id: 'preview-summary', key: 'weekly-summary', bot_id: '00000000-0000-4000-8000-000000000002', title: 'Weekly summary', summary: null, version: 3, updated_at: '2026-09-07T06:00:00Z', pinned: true, teams: [] },
];
// The HTML files of the pages that the phone opened, one for each version (`<id>-<version>-a3.html`: a3 is the page file
// that says where its title is, so a copy from an earlier app is read again). Past PAGE_FILES the folder keeps only the page
// that opens.
const PAGES = `${UPLOADS}/pages`;
// The files of chats with team agents that the phone opened (openFile).
const FILES = `${UPLOADS}/files`;
const PAGE_FILES = 20;
// The Library list of the Mac, read again each time the search or Pages opens (`opens`) and for each page that opens.
// Each key of a search and Pages wait for the read of their opening, which they do not start again. The read answers
// why it failed, or nothing.
let pageList: LvDocument[] = [];
// The team agents of the list (`team_bots`): the agent of each team page, by its team bot ID.
let pageBots: { id: string; name: string; team?: { room: string; name: string } | null }[] = [];
// The pages that a link opened by their keys, which the Library does not list (a team page of support-* or todos-*).
const keyedPages = new Map<string, LvDocument>();
const pageOf = (id: string): LvDocument | undefined => (useLive ? pageList : demoPages).find((d) => d.id === id) ?? keyedPages.get(id);
let pageListOpens = -1;
// The teams of this Mac (GET /v1/team/rooms), read with the list, for the share items of a page. A Mac without teams,
// or without the route, has none.
let teamRooms: { room: string; name: string; state: string }[] = [];
// Why the teams were not read: a Mac without the route has none, any other failure leaves them unknown.
let teamRoomsError = '';
let pageListRead: Promise<string> = Promise.resolve('');

// A Mac for a team only (503 `team_only` on the layout or the Library) keeps no pages: the phone asks it for none.
let teamOnlyMac = false;
const readPageList = async (): Promise<LvDocument[]> => {
  const reply = await (tunnel as Tunnel).request('GET', '/v1/documents', headers('GET', { 'Accept-Encoding': 'gzip' }));
  teamOnlyMac = teamOnlyMac || (reply.status === 503 && codeOf(reply) === 'team_only');
  if (reply.status !== 200) throw new Error(failureOf(reply));
  const listed = (await jsonOf(reply)) as { documents?: LvDocument[]; team_bots?: typeof pageBots };
  pageList = listed.documents ?? [];
  pageBots = listed.team_bots ?? [];
  const rooms = await (tunnel as Tunnel).request('GET', '/v1/team/rooms', headers('GET')).catch(() => null);
  teamRooms = rooms && rooms.status === 200 ? ((await jsonOf(rooms)) as { rooms?: typeof teamRooms }).rooms ?? [] : [];
  teamRoomsError = !rooms ? lastError || 'Your Mac is not connected.' : [200, 404].includes(rooms.status) ? '' : failureOf(rooms);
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

// The page of a search: the agent that wrote it (`writer`, a chat of the phone or a team agent of another Mac, and
// `owner`, its name), else the team of a page of another Mac.
const foundPage = (s: State, d: LvDocument, at: number): FoundPage => ({
  id: d.id, key: d.key ?? '', title: d.title, summary: d.summary ?? '', at, owner: writerOf(s, d)?.name ?? d.team?.name ?? '', writer: writerOf(s, d)?.id ?? '',
  pinned: d.pinned === true, team: d.team != null, room: d.team?.room ?? '', shared: !d.team && (d.teams ?? []).length > 0, shares: sharesOf(d),
  sharedWith: d.team ? '' : (d.teams ?? []).map((t) => t.name).join(', '),
});

// The teams that a page can go to: the Mac's, or in the demo the Gumroad team of its team preview.
const roomsNow = (): { room: string; name: string; state: string }[] => (useLive ? teamRooms : [{ room: team.room, name: team.name, state: 'active' }]);

// The share items of a page (PageShareItem.items): one for each active team of this Mac, Stop for a team that has the
// page, in the order of the names. A team page of another Mac has none, and so has a page of an older Mac.
const sharesOf = (d: LvDocument): FoundPage['shares'] => {
  if (d.team || !d.teams) return [];
  const has = new Set(d.teams.map((t) => t.room));
  const items = roomsNow().filter((r) => r.state === 'active').map((r) => ({ room: r.room, name: r.name, shared: has.has(r.room) }));
  const listed = new Set(items.map((i) => i.room));
  items.push(...d.teams.filter((t) => !listed.has(t.room)).map((t) => ({ room: t.room, name: t.name, shared: true })));
  return items.sort((a, b) => a.name.localeCompare(b.name) || a.room.localeCompare(b.room));
};

// MARK: Grow, Support and Ship

// The three pages of the business read the Mac's routes that the Swift app reads (BusinessHome, TodoLists): the to-dos
// (`/v1/todos`), the overview and support reports (`/v1/business/reports/<key>`) and the CSAT. A snapshot
// older than an hour is stale, and a figure that the Mac does not have shows a dash.
const money = (n: unknown): string => {
  if (typeof n !== 'number' || !Number.isFinite(n)) return '–';
  const a = Math.abs(n);
  const sign = n < 0 ? '-' : '';
  return a >= 1e9 ? `${sign}$${(a / 1e9).toFixed(1)}B` : a >= 1e6 ? `${sign}$${(a / 1e6).toFixed(1)}M` : a >= 1e3 ? `${sign}$${Math.round(a / 1e3)}K` : `${sign}$${Math.round(a)}`;
};
const count = (n: unknown): string => (typeof n === 'number' && Number.isFinite(n) ? String(Math.round(n)) : '–');
const num = (n: unknown): number => (typeof n === 'number' && Number.isFinite(n) ? n : 0);
const rec = (v: unknown): Record<string, unknown> => (typeof v === 'object' && v !== null ? (v as Record<string, unknown>) : {});
const list = (v: unknown): Record<string, unknown>[] => (Array.isArray(v) ? v.map(rec) : []);

// A person of the to-dos by name (TodoPeople): the name of their GitHub profile, which the Mac sends in `people` of
// /v1/todos, else the login with a capital, so the agent gumclaw reads Gumclaw.
const personName = (login: string, names: Map<string, string>): string => {
  const bare = login.endsWith('[bot]') ? login.slice(0, -5) : login;
  return names.get(login.toLowerCase()) ?? (bare.slice(0, 1).toUpperCase() + bare.slice(1));
};

// The line under a to-do (TodoIssue.detail): who has it, You for the person, and the day it came, as a tool for to-dos
// shows a to-do (the person, 2026-12-02: "remove all references to GitHub in the UI"), so no number, label or login.
// A blocker file of an agent without an issue names its person on its line `For:` (`for`, github_todos.py).
// The circle of the row is red for high priority (priority/high).
const todoOf = (raw: Record<string, unknown>, names: Map<string, string> = new Map()): Todo => {
  const labels = list(raw.labels).map((l) => String(l.name ?? ''));
  const areas = Array.isArray(raw.areas) ? (raw.areas as unknown[]).map(String) : [];
  const urgent = labels.includes('priority/high') || labels.includes('priority');
  const working = labels.includes('working');
  const area = ['finance', 'support', 'product'].find((a) => areas.includes(a)) ?? 'product';
  const assignee = Array.isArray(raw.assignees) && typeof raw.assignees[0] === 'string' ? raw.assignees[0] : '';
  const who = raw.mine === true ? 'You' : assignee !== '' ? personName(assignee, names) : typeof raw.for === 'string' ? raw.for : '';
  const day = typeof raw.created_at === 'string' ? dayOf(raw.created_at) : '';
  return {
    number: num(raw.number), title: String(raw.title ?? ''), list: area, urgent, working, mine: raw.mine === true, url: String(raw.url ?? ''),
    detail: [who, day].filter((t) => t !== '').join(' · '),
  };
};

// The to-dos that are blocker files of the agents, by number, with the version of the file that the Mac read: a hold
// answers the file, not an issue (closeTodo).
const todoFiles = new Map<number, { file: string; sha: string }>();

// The tiles of Grow: GMV of 30 days with its change, and the last twelve months' revenue, EBITDA and net income.
type TileIn = Omit<Tile, 'to'>;
// A tile opens the detail that `to` names (Support: conversations, resolution), or none.
const withTo = (tiles: TileIn[], to: Record<string, string> = {}): Tile[] => tiles.map((t) => ({ ...t, to: to[t.id] ?? '' }));
const SUPPORT_TO = { volume: 'conversations', open: 'conversations', unassigned: 'conversations', closed: 'resolution', resolution: 'resolution' };
const financeTiles = (data: Record<string, unknown>): Tile[] => {
  const gmv = rec(data.gmv);
  const m = rec(data.money);
  const change = typeof gmv.change_pct === 'number' ? `${gmv.change_pct >= 0 ? '+' : ''}${gmv.change_pct.toFixed(1)}% ${String(gmv.change_label ?? '')}`.trim() : '';
  return withTo([
    { id: 'gmv', label: 'GMV · 30 days', value: money(gmv.gmv_30d), note: change },
    { id: 'revenue', label: 'Revenue · LTM', value: money(m.ltm_revenue), note: '' },
    { id: 'ebitda', label: 'EBITDA · LTM', value: money(m.ltm_ebitda), note: typeof m.ebitda_margin_pct === 'number' ? `${m.ebitda_margin_pct.toFixed(1)}% margin` : '' },
    { id: 'net', label: 'Net income · LTM', value: money(m.ltm_net_income), note: '' },
  ]);
};

// The open conversations of the support report, the longest wait first, each with how long it waited from the last
// message of the customer.
const waitingOf = (data: Record<string, unknown>, zero: number): BizRow[] => list(rec(data.support).open).map((c) => {
  const at = Date.parse(String(c.lastUserEmailCreatedAt ?? c.createdAt ?? ''));
  const from = Number.isFinite(at) ? at : zero;
  return { id: String(c.slug ?? ''), title: String(c.subject ?? '(no subject)'), detail: String(c.emailFrom ?? ''), at: from, limited: true };
}).sort((a, b) => a.at - b.at);

// Support's tiles: the volume of the last seven days, open, unassigned and closed, and the CSAT of today.
// How long the conversations closed in the last 24 hours took, in minutes and sorted (SupportResolution): from the last
// email of the customer, else the creation, to the close, as of the time the report was made.
const resolutionOf = (data: Record<string, unknown>): number[] => {
  const reference = Date.parse(String(data.generatedAt ?? ''));
  if (!Number.isFinite(reference)) return [];
  const minutes: number[] = [];
  for (const t of list(rec(data.support).closed)) {
    const end = Date.parse(String(t.closedAt ?? ''));
    if (!Number.isFinite(end) || end > reference || reference - end > 86400000) continue;
    const from = Date.parse(String(t.lastUserEmailCreatedAt ?? ''));
    const start = Number.isFinite(from) ? from : Date.parse(String(t.createdAt ?? ''));
    if (Number.isFinite(start)) minutes.push(Math.max(0, (end - start) / 60000));
  }
  return minutes.sort((a, b) => a - b);
};

// A duration as SupportFormat.duration: minutes under an hour, else hours with one decimal; a dash for none.
const durationOf = (minutes: number | undefined): string => (minutes === undefined ? '—' : minutes >= 60 ? `${(minutes / 60).toFixed(1)}h` : `${Math.trunc(minutes)}m`);

// The closer who closed the most in the last 24 hours (SupportQueue.agents): "<name> closed <n>".
const topCloser = (closed: Record<string, unknown>): string => {
  const by = closed.byAgent;
  const rows = Array.isArray(by) ? list(by) : Object.entries(rec(by)).sort(([a], [b]) => (a < b ? -1 : 1)).map(([, v]) => rec(v));
  const best = rows.filter((r) => typeof r.count === 'number').map((r) => ({ name: String(r.displayName ?? '') || 'Unknown closer', n: num(r.count) }))
    .sort((a, b) => b.n - a.n)[0];
  return best ? `${best.name} closed ${best.n}` : '';
};

const supportTiles = (data: Record<string, unknown>, csat: Record<string, unknown>): Tile[] => {
  const s = rec(data.support);
  const minutes = resolutionOf(data);
  const median = minutes[Math.trunc(minutes.length / 2)];
  const p90 = minutes[Math.min(minutes.length - 1, Math.trunc(minutes.length * 0.9))];
  const counts = rec(s.counts);
  const volume = list(s.dailyVolume).slice(-7).reduce((n, d) => n + num(d.count), 0);
  const score = rec(csat.today).score;
  return withTo([
    { id: 'volume', label: 'Volume · 7 days', value: count(volume), note: '' },
    { id: 'open', label: 'Open', value: count(counts.all), note: '' },
    { id: 'unassigned', label: 'Unassigned', value: count(counts.unassigned), note: '' },
    { id: 'closed', label: 'Closed · 24 hours', value: count(rec(s.closedCount).total), note: topCloser(rec(s.closedCount)) },
    { id: 'resolution', label: 'Median resolution', value: durationOf(median), note: p90 === undefined ? '' : `90th percentile ${durationOf(p90)}` },
    { id: 'csat', label: 'CSAT · today', value: typeof score === 'number' ? `${score.toFixed(1)}` : '–', note: '' },
  ], SUPPORT_TO);
};

// The details that the tiles of Support open (SupportDetailView): the open conversations under the volume of each day,
// and the times to resolution with who closed them.
const BUCKETS = ['<15m', '15–30m', '30–60m', '1–2h', '2–4h', '4–8h', '8–24h', '>24h'];
const BUCKET_SHORT = ['<15m', '15m', '30m', '1h', '2h', '4h', '8h', '>24h'];
const bars = (rows: { id: string; label: string; short: string; count: number; late?: boolean }[]): Bar[] => {
  const most = Math.max(1, ...rows.map((r) => r.count));
  return rows.map((r) => ({ id: r.id, label: r.label, short: r.short, count: r.count, share: Math.round((r.count / most) * 100), late: r.late === true }));
};
// "2026-11-24" as "Nov 24".
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const dayOf = (raw: string): string => {
  const [y, m, d] = raw.slice(0, 10).split('-').map(Number);
  return y && m && d ? `${MONTHS[m - 1] ?? ''} ${d}` : raw;
};
const supportDetail = (data: Record<string, unknown>): Pick<Business, 'queue' | 'volume' | 'buckets' | 'closers' | 'resolved' | 'median' | 'p90'> => {
  const s = rec(data.support);
  const minutes = resolutionOf(data);
  const counts = [0, 0, 0, 0, 0, 0, 0, 0];
  for (const m of minutes) {
    const at = [15, 30, 60, 120, 240, 480, 1440].findIndex((limit) => m < limit);
    counts[at === -1 ? 7 : at] += 1;
  }
  const by = rec(s.closedCount).byAgent;
  const rows = Array.isArray(by) ? list(by) : Object.entries(rec(by)).sort(([a], [b]) => (a < b ? -1 : 1)).map(([, v]) => rec(v));
  const closers = rows.filter((r) => typeof r.count === 'number').map((r, i) => ({ id: `closer-${i}`, label: String(r.displayName ?? '') || 'Unknown closer', short: '', count: num(r.count) })).sort((a, b) => b.count - a.count);
  const volume = list(s.dailyVolume).filter((r) => typeof r.count === 'number').map((r) => ({ id: `day-${String(r.date ?? '')}`, label: dayOf(String(r.date ?? '')), short: dayOf(String(r.date ?? '')), count: num(r.count) }));
  const queue = list(s.open).map((c) => {
    const at = Date.parse(String(c.createdAt ?? ''));
    const when = Number.isFinite(at) ? dayOf(new Date(at).toISOString()) : '';
    const queueName = String(c.queue ?? '');
    return { id: String(c.slug ?? ''), title: String(c.subject ?? '(no subject)'), detail: [queueName === '' ? '' : queueName[0].toUpperCase() + queueName.slice(1), when].filter((t) => t !== '').join(' · '), at: Number.isFinite(at) ? at : 0, limited: false };
  });
  return {
    queue, volume: bars(volume), buckets: bars(counts.map((count, i) => ({ id: `bucket-${i}`, label: BUCKETS[i], short: BUCKET_SHORT[i], count, late: i >= 6 }))),
    closers: bars(closers), resolved: minutes.length,
    median: durationOf(minutes[Math.trunc(minutes.length / 2)]), p90: durationOf(minutes[Math.min(minutes.length - 1, Math.trunc(minutes.length * 0.9))]),
  };
};

// The demo's pages: figures and lines made up for the demo.
const demoBusiness = (zero: number): Business => ({
  todos: [
    { number: 412, title: 'Reconcile the November payout fees', list: 'finance', detail: 'You · Nov 30', urgent: true, working: false, mine: true, url: '' },
    { number: 409, title: 'Send the Q4 tax summary to the accountant', list: 'finance', detail: 'Gianfranco Piana · Nov 27', urgent: false, working: false, mine: false, url: '' },
    { number: 418, title: 'Reply to sellers about the refund delay', list: 'support', detail: 'Gumclaw · Dec 1', urgent: false, working: true, mine: false, url: '' },
    { number: 401, title: 'Write the help article for failed payouts', list: 'support', detail: 'You · Nov 25', urgent: false, working: false, mine: true, url: '' },
    { number: 395, title: 'Fix the slow library page on Android', list: 'product', detail: 'Gianfranco Piana · Nov 29', urgent: true, working: false, mine: false, url: '' },
    { number: 390, title: 'Decide the next Discover experiment', list: 'product', detail: 'You · Nov 26', urgent: false, working: false, mine: true, url: '' },
  ],
  finance: withTo([
    { id: 'gmv', label: 'GMV · 30 days', value: '$38.2M', note: '+4.1% vs the month before' },
    { id: 'revenue', label: 'Revenue · LTM', value: '$24.6M', note: '' },
    { id: 'ebitda', label: 'EBITDA · LTM', value: '$6.3M', note: '25.6% margin' },
    { id: 'net', label: 'Net income · LTM', value: '$5.1M', note: '' },
  ]),

  support: withTo([
    { id: 'volume', label: 'Volume · 7 days', value: '412', note: '' },
    { id: 'open', label: 'Open', value: '9', note: '' },
    { id: 'unassigned', label: 'Unassigned', value: '2', note: '' },
    { id: 'closed', label: 'Closed · 24 hours', value: '388', note: 'Mira closed 141' },
    { id: 'resolution', label: 'Median resolution', value: '42m', note: '90th percentile 3.4h' },
    { id: 'csat', label: 'CSAT · today', value: '4.7', note: '' },
  ], SUPPORT_TO),

  queue: [
    { id: 'c1', title: 'Payout still pending after 9 days', detail: 'Support · Nov 21', at: zero - 11 * HOUR, limited: false },
    { id: 'c2', title: 'Refund for a duplicate order', detail: 'Support · Nov 29', at: zero - 5 * HOUR, limited: false },
    { id: 'c3', title: 'Cannot upload a 2 GB file', detail: 'Support · Nov 30', at: zero - HOUR, limited: false },
  ],
  volume: bars([['Nov 25', 52], ['Nov 26', 61], ['Nov 27', 38], ['Nov 28', 44], ['Nov 29', 71], ['Nov 30', 80], ['Dec 1', 66]].map(([label, count]) => ({ id: `day-${label}`, label: String(label), short: String(label), count: Number(count) }))),
  buckets: bars([41, 96, 88, 72, 49, 27, 11, 4].map((count, i) => ({ id: `bucket-${i}`, label: BUCKETS[i], short: BUCKET_SHORT[i], count, late: i >= 6 }))),
  closers: bars([['Mira', 141], ['Jon', 118], ['Sam', 87], ['Ana', 42]].map(([label, count], i) => ({ id: `closer-${i}`, label: String(label), short: '', count: Number(count) }))),
  resolved: 388, median: '42m', p90: '3.4h',
  waiting: [
    { id: 'c1', title: 'Payout still pending after 9 days', detail: 'lee@studio.example', at: zero - 11 * HOUR, limited: true },
    { id: 'c2', title: 'Refund for a duplicate order', detail: 'sam@example.com', at: zero - 5 * HOUR, limited: false },
    { id: 'c3', title: 'Cannot upload a 2 GB file', detail: 'ana@example.com', at: zero - HOUR, limited: false },
  ],
  financeLate: 1, supportLate: 1, error: '', loaded: true, repository: '', closes: true,
});

// MARK: The arrangement

// The person's tabs and their settings, their layout (skills/coconut/references/layout.md): one file on the Mac,
// `layout.json` (`arrangement.json` before) in the folder of the Coconut agent, read with GET /v1/arrangement and
// written whole with PUT; the routes and the code keep the old word. The
// format is a list of tabs, each a list of blocks, so that a screen of several blocks needs no new format. The app reads
// each field it knows and keeps its default for the rest. The demo, and a Mac without the route, keep it on the phone.
interface Block { kind: string; page?: string; owner?: string; as?: string; from?: string | string[]; later?: string; sections?: boolean }
interface RawTab { name: string; symbol: string; blocks: Block[] }
// `oneBar` is the layout of one bar (docs/exact.md, One bar): no tab bar, Home and the bar of one agent. `text` is a
// step of the text size that a sentence set. A missing key is the default.
interface RawArrangement { version: number; opens: string; search?: string; tabs: RawTab[]; oneBar?: boolean; text?: string }
// The version of the file that this app reads whole. An older file (version 1: the tabs of Maker or of Manager, a
// `preset`, a `oneBar` from before 2026-12-04) keeps only its text size and shows the default (the owner, 2026-12-04:
// "I want Grow, Support, Ship and Chat as the 4"). The app writes version 2, so a choice made from then on stays.
const VERSION = 2;
// Grow, Support and Ship keep the code names of the Swift app's tabs: finance, support and product.
const KINDS = ['finance', 'support', 'product', 'inbox', 'chats', 'pages', 'page'];
const MOST_TABS = 4;
// A tab's name is one or two short words, at most 10 characters, as Apple's own tab labels: longer names crowd the tab
// bar. A longer name shows as its first words that fit, never cut inside a word (a first word over 10 ends with "…").
const NAME_MOST = 10;
const LITTLE = new Set(['a', 'an', 'the', 'of', 'by', 'for', 'to', 'in', 'on', 'at', 'and', 'or', 'with', '&']);
const shortName = (name: string): string => {
  const words = name.trim().split(/\s+/).filter((w) => w !== '');
  let out = '';
  for (const w of words) {
    const next = out === '' ? w : `${out} ${w}`;
    if (next.length > NAME_MOST) break;
    out = next;
  }
  // A name does not end on a little word: "Revenue by category" is "Revenue", not "Revenue by".
  const kept = out.split(' ');
  while (kept.length > 1 && LITTLE.has(kept[kept.length - 1].toLowerCase())) kept.pop();
  out = kept.join(' ');
  return out !== '' ? out : words.length > 0 ? `${words[0].slice(0, NAME_MOST - 1)}…` : '';
};
// The pages that the Coconut agent makes from a guide of its skill (skills/coconut/SKILL.md, references/*-page.md), by
// key, with the name that the person reads: a pinned page that is not there yet asks Coconut to make it.
const GUIDES: Record<string, string> = { spend: 'Spend', people: 'People and agents', status: 'Status' };
const NAMES: Record<string, string> = { finance: 'Grow', support: 'Support', product: 'Ship', inbox: 'Inbox', chats: 'Chats', pages: 'Pages' };
const SYMBOLS: Record<string, string> = {
  finance: 'chart.xyaxis.line', support: 'lifepreserver.fill', product: 'hammer.fill', inbox: 'tray', chats: 'bubble.left', pages: 'rectangle.3.group', page: 'doc.text',
};
// The default (the owner, 2026-12-04: "four tabs, no pages in the actual tab bar. I want Grow, Support, Ship and Chat as
// the 4"): the tab bar of the former Swift app (HomeTab), Grow first, with the search under Chat's title and Chat in
// sections. Ship's rocket is no SF Symbol, so it keeps the hammer. The cards that wait are rows of Ship and of their
// chats, and the pages open from the Library row of You. The starting arrangements Manager and Maker, and the question
// of the first start, are gone: Manager is this default.
const defaultArrangement = (): RawArrangement => ({
  version: VERSION, opens: 'finance', search: 'chats', tabs: [
    { name: 'Grow', symbol: 'chart.xyaxis.line', blocks: [{ kind: 'finance' }] },
    { name: 'Support', symbol: 'lifepreserver.fill', blocks: [{ kind: 'support' }] },
    { name: 'Ship', symbol: 'hammer.fill', blocks: [{ kind: 'product' }] },
    { name: 'Chat', symbol: 'bubble.left.and.bubble.right.fill', blocks: [{ kind: 'chats', sections: true }] },
  ],
});
// A file is a JSON object; with no tabs (only {"version": 2, "oneBar": true}) it shows the default tabs and keeps its
// fields. No file shows the default.
const filed = (value: unknown): boolean => typeof value === 'object' && value !== null && !Array.isArray(value);
const filedJson = (json: string): boolean => {
  try {
    return json !== '' && filed(JSON.parse(json));
  } catch {
    return false;
  }
};
const tabId = (t: RawTab): string => (t.blocks[0].kind === 'page' ? `page:${t.blocks[0].page}` : t.blocks[0].kind);
const textOf = (value: unknown, most: number): string => (typeof value === 'string' ? value.trim().slice(0, most) : '');

// A file as the app uses it: known kinds, each kind once (a page once by its key), at most four tabs and at least one,
// and `opens` one of them. A file that is no object gives the default; one with no tab left gets the default tabs.
// A file of an older version gives the default with its own text size.
const arrangementOf = (value: unknown): RawArrangement => {
  if (!filed(value)) return defaultArrangement();
  if ((value as { version?: unknown }).version !== VERSION) {
    const size = String((value as { text?: unknown }).text);
    return { ...defaultArrangement(), ...(TEXT_STEPS.includes(size) && size !== 'normal' ? { text: size } : {}) };
  }
  const seen = new Set<string>();
  const tabs: RawTab[] = [];
  const listed = (value as { tabs?: unknown }).tabs;
  for (const raw of Array.isArray(listed) && listed.length > 0 ? listed : defaultArrangement().tabs) {
    const r = (typeof raw === 'object' && raw !== null ? raw : {}) as Record<string, unknown>;
    const first = (Array.isArray(r.blocks) ? r.blocks[0] : null) as Record<string, unknown> | null;
    const kind = textOf(first?.kind, 20);
    const page = textOf(first?.page, 200);
    if (!first || !KINDS.includes(kind) || (kind === 'page' && page === '')) continue;
    // A page's `owner` is a team, by its name or ID; none is the person's own page, as in an older file.
    const owner = textOf(first?.owner, 200);
    const block: Block = kind === 'page' ? { kind, page, ...(owner !== '' ? { owner } : {}) } : kind === 'inbox' ? {
      kind, as: first.as === 'list' ? 'list' : 'stack', later: 'end',
      from: Array.isArray(first.from) ? first.from.filter((n): n is string => typeof n === 'string') : 'all',
    } : kind === 'chats' && first.sections === true ? { kind, sections: true } : { kind };
    const tab: RawTab = { name: textOf(r.name, 20) || NAMES[kind] || page, symbol: textOf(r.symbol, 60) || SYMBOLS[kind], blocks: [block] };
    if (seen.has(tabId(tab)) || tabs.length >= MOST_TABS) continue;
    seen.add(tabId(tab));
    tabs.push(tab);
  }
  if (tabs.length === 0) return arrangementOf({ ...(value as object), tabs: [] });
  const v = value as { opens?: unknown; search?: unknown };
  const opens = textOf(v.opens, 220);
  // The search sits under the title of the chats tab only while there is one; a file with tabs and without `search`
  // keeps the search tab, and one without tabs has the search of the default tabs that it shows.
  const own = Array.isArray(listed) && listed.length > 0;
  const search = (v.search === 'chats' || (!own && v.search !== 'tab')) && seen.has('chats') ? 'chats' : 'tab';
  const extra = value as { oneBar?: unknown; text?: unknown };
  const text = TEXT_STEPS.includes(String(extra.text)) && extra.text !== 'normal' ? String(extra.text) : '';
  return {
    version: VERSION, opens: seen.has(opens) ? opens : tabId(tabs[0]), search, tabs,
    ...(extra.oneBar === true ? { oneBar: true } : {}), ...(text !== '' ? { text } : {}),
  };
};
const parsedOf = (json: string): RawArrangement => {
  try {
    return arrangementOf(json === '' ? null : JSON.parse(json));
  } catch {
    return defaultArrangement();
  }
};

// The arrangement as the view reads it: each tab with its id and kind, Inbox's settings, the file as JSON (the phone
// keeps it), and where it is kept: `mac`, `phone` (the demo) or `old` (a Mac without the route).
const layoutOf = (a: RawArrangement, where: string, unkept = false): Layout => {
  const inbox = a.tabs.find((t) => t.blocks[0].kind === 'inbox')?.blocks[0];
  const chats = a.tabs.find((t) => t.blocks[0].kind === 'chats')?.blocks[0];
  return {
    oneBar: a.oneBar === true, textSize: TEXT_SIZES[a.text ?? 'normal'] ?? 'medium',
    // A page's tab takes the slot page1 to page4 of the routes, in the order of the tabs.
    tabs: a.tabs.map((t, i) => ({
      id: tabId(t), kind: t.blocks[0].kind, name: shortName(t.name), symbol: t.symbol, page: t.blocks[0].page ?? '',
      // Coconut makes the person's own page from a guide, never a team's.
      owner: t.blocks[0].owner ?? '', guide: t.blocks[0].owner || !Object.hasOwn(GUIDES, t.blocks[0].page ?? '') ? '' : GUIDES[t.blocks[0].page ?? ''],
      slot: t.blocks[0].kind !== 'page' ? t.blocks[0].kind : `page${a.tabs.slice(0, i + 1).filter((o) => o.blocks[0].kind === 'page').length}`,
    })),
    opens: a.opens, inboxAs: inbox?.as ?? 'stack', inboxFrom: Array.isArray(inbox?.from) ? inbox.from : [],
    // Without a file the default shows and the file stays empty, so the phone keeps no copy of a default.
    json: unkept ? '' : JSON.stringify(a), where,
    search: a.search === 'chats' ? 'chats' : 'tab', sections: chats?.sections === true,
  };
};

// A change of the arrangement, as a menu or a sheet of the app asks it. Each returns the new file, or null when the change
// is not allowed (the last tab, a fifth tab, a tab that is not there).
const arranged = (a: RawArrangement, op: string, x: string, y: string): RawArrangement | null => {
  // The layout of one bar, on or off: the tabs stay in the file for the way back.
  if (op === 'oneBar') return arrangementOf({ ...a, oneBar: x === 'on' });
  const at = a.tabs.findIndex((t) => tabId(t) === x);
  const tabs = [...a.tabs];
  if (op === 'opens' && at >= 0) return { ...a, opens: x };
  if (op === 'rename' && at >= 0 && y.trim() !== '') {
    if (y.trim().length > NAME_MOST) return null;
    tabs[at] = { ...tabs[at], name: y.trim() };
  }
  else if (op === 'symbol' && at >= 0 && y !== '') tabs[at] = { ...tabs[at], symbol: y };
  else if (op === 'move' && at >= 0) {
    const to = at + (y === 'left' ? -1 : 1);
    if (to < 0 || to >= tabs.length) return null;
    [tabs[at], tabs[to]] = [tabs[to], tabs[at]];
  } else if (op === 'remove' && at >= 0 && tabs.length > 1) tabs.splice(at, 1);
  else if (op === 'add' && tabs.length < MOST_TABS) {
    // `x` is the key of the page and its title, apart by a tab; `y` the room of a team's page, its `owner`.
    const [key, title] = x.split('\t');
    if (!key || !title || tabs.some((t) => tabId(t) === `page:${key}`)) return null;
    tabs.push({ name: shortName(title), symbol: 'doc.text', blocks: [{ kind: 'page', page: key, ...(y !== '' ? { owner: y } : {}) }] });
  }
  else if ((op === 'inboxAs' || op === 'inboxFrom') && at >= 0 && tabs[at].blocks[0].kind === 'inbox') {
    const block = tabs[at].blocks[0];
    const from = Array.isArray(block.from) ? block.from : [];
    const next = op === 'inboxAs' ? { ...block, as: y === 'list' ? 'list' : 'stack' }
      : { ...block, from: y === '' ? 'all' : from.includes(y) ? (from.length > 1 ? from.filter((n) => n !== y) : 'all') : [...from, y] };
    tabs[at] = { ...tabs[at], blocks: [next] };
  } else return null;
  return arrangementOf({ ...a, tabs });
};

// MARK: The one Decisions call of the one bar

// The steps of the text size, as shares of the system's size (Exact's setRootFontSize), so Dynamic Type still counts.
const TEXT_STEPS = ['smaller', 'normal', 'bigger', 'biggest'];
const TEXT_SIZES: Record<string, string> = { smaller: '87.5%', normal: 'medium', bigger: '115%', biggest: '130%' };
// How long the bar waits for the Mac's decision before the words go to the agent as they are.
const DECIDE_WAIT = 2500;

// A change of the layout that a decision names, for the parts that the one bar has: the tab bar (the one bar off or
// on), the text size, and a reset of both. Anything else answers why it cannot change.
const layoutChange = (a: RawArrangement, element: string, operation: string): RawArrangement | string => {
  if (operation === 'reset_all') return arrangementOf({ ...a, text: 'normal' });
  if (element === 'tab_bar' && (operation === 'hide' || operation === 'show')) return arrangementOf({ ...a, oneBar: operation === 'hide' });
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

// The demo's decision, with no Mac: the keyword matcher of the layout, an option of the card whose label the words
// hold, a place whose name holds a word of the words (not for a question), else work for the agent.
const demoDecision = (sentence: string, card: string, options: string, go: string): Record<string, unknown> => {
  const layout = matchLocally(sentence, 'demo');
  if (layout.isLayout) return { action: 'layout', element: layout.element, operation: layout.operation };
  const said = sentence.toLowerCase();
  const option = card === '' ? undefined : fieldsOf(options).find(([, label]) => label && said.includes(label.toLowerCase()));
  if (option) return { action: 'answer', option: option[0] };
  // A question is work for the agent, even when it names a place ("How many orders did we get this week?").
  if (said.trim().endsWith('?') || /^(how|what|why|when|who|which|where|is|are|do|did|does|can|could|should|will)\b/.test(said.trim())) return { action: 'ask' };
  const words = said.split(/\W+/).filter((w) => w.length > 3);
  const place = fieldsOf(go).find(([, , name]) => name && words.some((w) => name.toLowerCase().includes(w)));
  if (place) return { action: 'open', target: place[1], targetKind: place[0] };
  return { action: 'ask' };
};

// The task that the Mac made for the last send of each chat (Ask Coconut reads it), and the demo's answer.
const sentTasks = new Map<string, string>();
let demoTold: { line: string; chat: string; done: boolean } = { line: '', chat: '', done: false };

// Whether the Mac has the routes, as the last read of a round found: false after a 404.
let macArranges = true;
// The file that the last change wrote, until the next read of the Mac's file.
let lastArranged: string | null = null;
// The Mac's file as it was read or last written, with every field, and the field that the last sentence changed, with
// its value before and the value that this phone wrote (for its Undo).
let rawFile: Record<string, unknown> | null = null;
let undoField: { field: 'oneBar' | 'text'; before: unknown; after: unknown } | null = null;
const fieldOf = (a: RawArrangement, field: 'oneBar' | 'text'): unknown => (field === 'oneBar' ? a.oneBar === true : a.text ?? 'normal');
// The Mac's file as it is now, read just before a change of one field. False when the Mac did not answer: then the
// change does not go, so it never writes over a file that the phone did not read. A Mac that keeps no layout (team
// only, or without the route) answers too: the phone changes its own file then.
// The answer is why there is no fresh read, or '' after one. A Mac that cannot read its own file (`error`) gives no read.
const readRaw = async (): Promise<string> => {
  const silent = 'your Mac did not answer. Try again.';
  if (!connected()) return silent;
  try {
    const reply = await (tunnel as Tunnel).request('GET', '/v1/arrangement', headers('GET'));
    if (reply.status !== 200) return reply.status === 404 || (reply.status === 503 && codeOf(reply) === 'team_only') ? '' : silent;
    const body = (await jsonOf(reply)) as { arrangement?: unknown; error?: unknown };
    if (typeof body.error === 'string') return `your Mac could not read its layout file (${body.error})`;
    rawFile = filed(body.arrangement) ? (body.arrangement as Record<string, unknown>) : null;
    return '';
  } catch {
    return silent;
  }
};
// The Mac's file with every field that the app does not know. A file of an older version loses the fields that count
// no longer (`preset`, its `oneBar`, its tabs) and gets the fields of the arrangement that the app shows for it.
const currentFile = (raw: Record<string, unknown> | null, a: RawArrangement): Record<string, unknown> => {
  if (!raw) return { ...a };
  if (raw.version === VERSION) return raw;
  const { preset: _preset, oneBar: _oneBar, text: _text, ...rest } = raw;
  return { ...rest, ...a };
};
// One field (the one bar or the text size) changed in the Mac's file as it is now, so an agent's other edits stay; a
// relative step counts from that file too. A phone that keeps the layout itself changes its own file. An agent's write
// between the read and the write is lost (docs/exact.md).
const withField = async (live: boolean, local: string, change: (a: RawArrangement) => RawArrangement | string):
    Promise<{ file: Record<string, unknown>; now: RawArrangement; field: 'oneBar' | 'text'; before: unknown } | string> => {
  const unread = live ? await readRaw() : '';
  if (unread !== '') return `The layout did not change: ${unread}`;
  const current = rawFile ? arrangementOf(rawFile) : parsedOf(local);
  const next = change(current);
  if (typeof next === 'string') return next;
  const field = fieldOf(next, 'oneBar') !== fieldOf(current, 'oneBar') ? 'oneBar' : 'text';
  const now = arrangementOf({ ...current, [field]: fieldOf(next, field) });
  return { file: { ...currentFile(rawFile, current), [field]: fieldOf(next, field) }, now, field, before: fieldOf(current, field) };
};
// A Mac that keeps no layout for the phone: one that runs Coconut for a team only (503 `team_only`), or one without the
// route (404). The phone keeps the layout then.
const keptHere = (error: unknown): boolean => (error as { code?: unknown }).code === 'team_only' || failed(error) === 'This route was not found.';

// What a page asks the app: one JSON object with a `type`. A link is an http(s) address of at most 2,048 characters,
// with a host and no user name, spaces or control characters. The host is a name whose last label starts with a letter,
// or four numbers of 0 to 255, so a browser reads it as the app shows it (it would read 192.0.513 as 192.0.2.1).
const LINK = /^https?:\/\/([a-z0-9.-]+)(:\d{1,5})?(?:[/?#][^\s\u0000-\u001f\u007f]*)?$/i;
const NAME = /(^|\.)[a-z][a-z0-9-]*\.?$/i;
const IPV4 = /^((25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)$/;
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
    const found = ask.type === 'link' && typeof ask.url === 'string' && ask.url.length <= 2048 ? LINK.exec(ask.url) : null;
    const name = found ? found[1].toLowerCase() : '';
    if (!found || !(NAME.test(name) || IPV4.test(name))) return none;
    return { ...none, type: 'link', url: ask.url as string, host: name + (found[2] ?? '') };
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
// The agent of a name or an ID: an agent of this Mac (`id`, its conversation), or a team agent (`team`, its team bot
// ID and room). None for a name that no agent has.
const agentOf = (s: State, named: string): { id: string; name: string; team: string } | null => {
  const want = named.trim().toLowerCase();
  const own = s.projects.find((p) => p.id === named || p.name.toLowerCase() === want);
  if (own) return { id: own.id, name: own.name, team: '' };
  const bot = pageBots.find((b) => b.id === named || b.name.toLowerCase() === want);
  if (bot) return { id: bot.id, name: bot.name, team: bot.team?.room ?? '' };
  // A team agent that takes direct messages has its one-to-one chat (`dm-t-<room>-<entry>`), also in the demo.
  const direct = [...s.chats.values()].find((c) => isAgentMain(c) && (c.id === `dm-${named}` || c.projectName.toLowerCase() === want));
  return direct ? { id: direct.id.slice(3), name: direct.projectName, team: direct.id.split('-')[2] ?? '' } : null;
};
// The one-to-one chat with a team agent, when it takes direct messages.
const directWith = (s: State, agent: { id: string; team: string }): string => (agent.team && s.chats.has(`dm-${agent.id}`) ? `dm-${agent.id}` : '');
// The agent that wrote a page: for a team page its team agent, else the agent of its conversation.
const writerOf = (s: State, d: LvDocument): { id: string; name: string; team: string } | null => {
  if (d.team) {
    const bot = pageBots.find((b) => b.id === d.bot_id);
    return bot ? { id: bot.id, name: bot.name, team: d.team.room ?? bot.team?.room ?? '' } : null;
  }
  const chat = s.chats.get(d.bot_id);
  return chat ? { id: chat.id, name: chat.projectName || chat.label, team: '' } : null;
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
    // A key that the Library lists opens that page; another key asks the Mac, which also finds a hidden team page.
    const listed = (useLive ? pageList : demoPages).find((d) => d.key === target);
    return { ...none, type: 'page', url, line: '', page: listed ? listed.id : useLive ? target : '' };
  }
  if (kind === 'chat') {
    const agent = agentOf(s, target);
    // A team agent opens in its one-to-one chat. One that takes no direct messages opens nothing.
    const chat = !agent ? '' : agent.team ? directWith(s, agent) : agent.id;
    return chat && s.chats.has(chat) ? { ...none, type: 'chat', url, line: '', chat } : none;
  }
  if (kind === 'ask') {
    const words = (query.get('text') ?? '').trim();
    const page = pageOf(pageId);
    const agent = target ? agentOf(s, target) : page ? writerOf(s, page) : null;
    if (!agent || words === '' || words.length > 4000) return none;
    return { ...none, type: 'ask', url, line: `Sent to ${agent.name}`, chat: agent.team ? directWith(s, agent) : agent.id };
  }
  const card = cardIn(s, target);
  const choice = (query.get('answer') ?? '').trim().toLowerCase();
  const option = card?.card.status === 'pending' ? card.card.options.find((o) => o.id.toLowerCase() === choice || o.label.toLowerCase() === choice) : undefined;
  if (!card || !option) return none;
  return { ...none, type: 'todo', url, line: `Answered: ${option.label}`, chat: card.chat.id };
};

// A page that did not open, and why. `old` is a Mac whose service has no route for pages.
const pageFailed = (id: string, title: string, error: string, old = false): PageFile => ({ id, key: '', title, path: '', error, old });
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

// A new conversation with a team agent (the pencil's menu): its first Send starts it on the Mac (`thread: "new"`), and
// the chat takes the place of the new conversation. A Mac without conversations gets the words in the one conversation
// with the agent, with no error shown, as a Mac that takes no new chat of an agent of its own. Reply in chat of a card
// of the agent (`ref`) starts it as the answer to the question (`reply_to`), and the Mac closes the card.
const startThread = async (s: State, main: ChatState, words: string, at: number, ref: string, store: Store, storage: Storage, native?: NativeModule | null): Promise<{ id: string }> => {
  const bot = main.bot ?? main.id.slice(3);
  const held = ref === '' ? null : cardIn(s, ref)?.card ?? (decisions.get(ref) ? cardOf(decisions.get(ref) as LvDecision, decisions) : null);
  const asked = ref === '' ? null : questionOf(s, ref, held);
  const question = asked && asked.chat === main.id ? asked.entry : '';
  s.counter += 1;
  let thread = `demo${s.counter}`;
  if (useLive) {
    const direct = directOf(main.id);
    if (!direct) return { id: '' };
    if (direct.thread === '') {
      // Reply in chat of a card answers its question in the one conversation, so the Mac closes the card there too.
      // The entry goes as `reply_to` also when the phone does not hold the question.
      const asking = question ? main.messages.find((m) => m.entry === question)?.id ?? '' : '';
      if ((await sources.queueMessage([main.id, words, [], [], at, asking], store, storage, native)).id === '') return { id: '' };
      const queued = unsent.get(main.id);
      if (queued && question) queued.reply = question;
      return (await sources.sendMessage([main.id], store, storage, native)).ok ? { id: main.id } : { id: '' };
    }
    try {
      const made = (await write('POST', `/v1/team/rooms/${encodeURIComponent(direct.room)}/directs/${encodeURIComponent(bot)}/messages`, { text: words, thread: 'new', ...(question ? { reply_to: question } : {}) })) as { thread?: string };
      if (!made.thread) return { id: '' };
      thread = made.thread;
    } catch (error) {
      lastError = failed(error);
      return { id: '' };
    }
    // The Mac has the message: a read that fails now is no failure of the send.
    await readTeams(tunnel as Tunnel).catch(() => undefined);
    if (latest) liveState = fromSnapshot(latest);
    version += 1;
  }
  const id = threadChatId(bot, thread);
  const state = ensure();
  // Until the Mac lists it (and always in the demo), the conversation is its first message.
  if (!state.chats.has(id)) {
    const title = words.split('\n')[0].trim();
    const quote = held && question ? { quote: held.title, quoteAuthor: main.projectName } : {};
    state.chats.set(id, named({
      ...main, id, title, label: title, messages: [message(`${id}-1`, 'text', true, localAt(state, at), words, { reads: true, entry: thread, ...quote })], unread: 0, readMark: '',
      archived: false, bot, thread,
    }));
  }
  // The demo closes the card, as the Mac does once the answer is in the log.
  if (!useLive && held && question) held.status = 'replied';
  return { id };
};

// Delete of a conversation with a team agent (PUT <chat>/threads/<id>), its Undo and its Restore. The list of the Mac
// leaves an archived conversation out, so the phone keeps it under Deleted chats until the list shows it again.
const archiveThread = async (s: State, chat: ChatState, on: boolean): Promise<{ ok: boolean; error: string }> => {
  if (useLive) {
    const direct = directOf(chat.id);
    if (!direct) return { ok: false, error: '' };
    try {
      await write('PUT', `/v1/team/rooms/${encodeURIComponent(direct.room)}/directs/${encodeURIComponent(direct.other)}/threads/${encodeURIComponent(direct.thread)}`, { archived: on });
    } catch (error) {
      return { ok: false, error: failed(error) };
    }
    if (on) archivedThreads.set(chat.id, direct);
    else archivedThreads.delete(chat.id);
    await readTeams(tunnel as Tunnel).catch(() => undefined);
    if (latest) liveState = fromSnapshot(latest);
  } else {
    chat.archived = on;
  }
  version += 1;
  return { ok: true, error: '' };
};

// MARK: Notifications (PushNotificationSettingsView of the Swift app)

// The person's notification settings, the same on each device of the Mac (notification_settings.py), as the last read of
// GET /v1/state/settings or the last answer of PUT /v1/settings/notifications gave them. Undefined: not read yet. Null:
// the Mac sent none, so it is older than them.
type NotifySettings = { paused_until: string | null; people: string; agents: string; github?: string | null; mail?: string | null };
// The work hours of this iPhone (push_schedule.py), as GET /v1/device/push answers them.
type Schedule = { enabled: boolean; start: string; end: string; timezone: string; weekdays: number[]; outside: string };
let macNotify: NotifySettings | null | undefined;
// GET /v1/device/push and whether the Mac has a GitHub login and a Google connection, read once for each opening of the
// screen (`notifyRound`).
let macSchedule: Schedule | null = null;
let githubConnected: boolean | undefined;
let googleConnected: boolean | undefined;
let notifyRead = -1;
// The last registration of this run (registerPhonePush): a change of the work hours sends it again with them, since
// PUT /v1/device/push needs the token, and the route of the relay when the Mac keeps one (push.py registration).
let lastPush: { subscription: PushSubscription; config: PushConfig; environment: 'development' | 'production'; route?: RelayRoute } | null = null;
// The demo's settings, as the Swift app's demo has them, changed in memory.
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
  } catch (error) {
    teamOnlyMac = teamOnlyMac || (error as { code?: string }).code === 'team_only';
    return fallback;
  }
};

const sources: Sources = {
  loadSaved: (_args, store) => {
    const saved = loadPairing(store);
    return { paired: saved !== null, macName: saved?.macName ?? '', deviceId: saved?.deviceId ?? '' };
  },

  // The APNs token of @exact/push to the Mac, with a route of the relay when the Mac has the relay and the relay takes
  // this build (PushRegistration.sync of the Swift app), else with no route (relayOrDirect). It runs again when the
  // token changes and when the connection opens; a token the Mac has already got from this run of the app is not sent
  // again. The environment is App Attest's, which comes from the same provisioning profile as aps-environment: a
  // development profile (a build installed by cable) gives development. The app id is the bundle id of the installed
  // binary (com.gumroad.coconut from TestFlight, else the id of app.json or of scripts/exact-own-id.sh): the relay
  // checks App Attest against it and uses it as the APNs topic.
  registerPhonePush: async ([subscription, status, open], store) => {
    const apple = (subscription as PushSubscription | null)?.apple;
    const token = apple?.deviceToken ?? '';
    const saved = loadPairing(store);
    if (!apple || !token || !open || !saved) return { ok: false };
    const environment = (status as { apple?: { environment?: string } | null })?.apple?.environment === 'development' ? 'development' : 'production';
    const config = (await write('GET', '/v1/push/config', new Uint8Array())) as PushConfig;
    const route = await relayOrDirect({
      relay: RELAY, appId: apple.appId, fetch, attest, resetAttestation, keys: () => newKeys(), random,
      get: () => store.get(PUSH), set: (value) => store.set(PUSH, value),
    }, saved.deviceId, token, environment, config);
    const signed = [saved.deviceId, token, environment, route?.route_id ?? '', route?.send_token ?? ''].join(':');
    lastPush = { subscription: subscription as PushSubscription, config, environment, route };
    if (signed === pushedAs) return { ok: true };
    await registerPush(write, subscription as PushSubscription, config, environment, route);
    pushedAs = signed;
    return { ok: true };
  },

  // The Notifications screen and the row of You that opens it. The settings of the Mac come with its settings
  // (readSettings); the work hours of this iPhone, and whether the Mac has GitHub and Gmail, are read once for each
  // opening (`round`). `minute` is the minute since launch, so a pause that ended shows as ended.
  loadNotify: async ([live, _version, round, minute, zone, locale, zero]): Promise<Notify> => {
    const now = zero + minute * MINUTE;
    let settings: NotifySettings | null | undefined = demoNotify;
    let schedule: Schedule = { ...demoSchedule, timezone: demoSchedule.timezone || zone };
    let github = true, mail = false, registered = true, error = '';
    if (live) {
      if (round !== notifyRead) {
        notifyRead = round;
        if (macNotify === undefined) {
          const read = await readOr<{ notifications?: NotifySettings | null } | null>('/v1/state/settings', null);
          if (read) macNotify = read.notifications ?? null;
        }
        const status = await readOr<{ schedule?: Schedule } | null>('/v1/device/push', null);
        if (status?.schedule) macSchedule = status.schedule;
        githubConnected = (await readOr<{ connected?: boolean } | null>('/v1/settings/github', null))?.connected;
        googleConnected = (await readOr<{ connected?: boolean } | null>('/v1/settings/google', null))?.connected;
      }
      // A Mac for a team only keeps no settings and no work hours: each message of a team agent notifies
      // (team_phone_push.py). Only iOS's permission is the person's there.
      if (teamOnlyMac) {
        return { ready: true, error: '', known: false, teamOnly: true, pauseEnd: 0, pauseText: '', people: 'all', agents: 'all', github: '', mail: '',
          registered: lastPush !== null, outside: 'same', start: '09:00', end: '18:00', hours: '', times: [], days: [], detail: '' };
      }
      settings = macNotify;
      if (settings === undefined) error = lastError || 'Your Mac is not connected.';
      schedule = macSchedule ?? { enabled: false, start: '09:00', end: '18:00', timezone: zone, weekdays: [1, 2, 3, 4, 5, 6, 7], outside: 'urgent' };
      github = settings?.github != null && githubConnected !== false;
      mail = settings?.mail != null && googleConnected === true;
      registered = lastPush !== null;
    }
    const pauseEnd = settings?.paused_until ? Date.parse(settings.paused_until) || 0 : 0;
    const outside = schedule.enabled ? schedule.outside : 'same';
    const hours = hoursText(schedule, zone);
    return {
      ready: settings !== undefined, error, known: settings != null, teamOnly: false, pauseEnd, pauseText: pauseEnd ? pauseTextOf(pauseEnd, now, zone, locale) : '',
      people: settings?.people ?? 'all', agents: settings?.agents ?? 'all',
      github: github ? settings?.github ?? 'mentions' : '', mail: mail ? settings?.mail ?? 'important' : '',
      registered, outside, start: schedule.start, end: schedule.end, hours, times: timesOf(schedule),
      days: WEEKDAYS.map((name, i) => ({ value: String(i + 1), title: name, chosen: schedule.weekdays.includes(i + 1) })),
      detail: outside === 'same' ? 'At any time' : `Work hours ${hours}`,
    };
  },

  // A choice of the Notifications screen, at once. What notifies and the pause go to the Mac's settings
  // (PUT /v1/settings/notifications), which answers all of them. The work hours go with a new registration of this
  // iPhone (PUT /v1/device/push), in the phone's zone, and are read back. The demo changes its copies.
  setNotify: async ([key, value, now, offset, zone, live]): Promise<{ ok: boolean; error: string }> => {
    try {
      if (key === 'people' || key === 'agents' || key === 'github' || key === 'mail' || key === 'pause' || key === 'resume') {
        const body = key === 'pause' ? { paused_until: new Date(pauseEndOf(value, now, offset)).toISOString() }
          : key === 'resume' ? { paused_until: null } : { [key]: value };
        if (live) macNotify = (await write('PUT', '/v1/settings/notifications', body)) as NotifySettings;
        else Object.assign(demoNotify, body);
        version += 1;
        return { ok: true, error: '' };
      }
      const base: Schedule = live ? (macSchedule ?? { enabled: false, start: '09:00', end: '18:00', timezone: zone, weekdays: [1, 2, 3, 4, 5, 6, 7], outside: 'urgent' }) : demoSchedule;
      const next: Schedule = { ...base, weekdays: [...base.weekdays], timezone: zone };
      if (key === 'outside') {
        next.enabled = value !== 'same';
        next.outside = value === 'nothing' ? 'nothing' : 'urgent';
      } else if (key === 'start') next.start = value;
      else if (key === 'end') next.end = value;
      else if (key === 'day') {
        const day = Math.abs(Number(value));
        next.weekdays = value.startsWith('-') ? next.weekdays.filter((d) => d !== day) : [...new Set([...next.weekdays, day])].sort();
      }
      if (next.start >= next.end) return { ok: false, error: 'Start must be before end.' };
      if (next.weekdays.length === 0) return { ok: false, error: 'Choose at least one work day.' };
      if (!live) {
        Object.assign(demoSchedule, next);
        version += 1;
        return { ok: true, error: '' };
      }
      if (!lastPush) return { ok: false, error: 'Turn on notifications to choose when this iPhone notifies.' };
      const { outside, ...hours } = next;
      await registerPush(write, lastPush.subscription, lastPush.config, lastPush.environment, lastPush.route, { schedule: hours, outside_work_hours: outside });
      const status = await readOr<{ schedule?: Schedule } | null>('/v1/device/push', null);
      macSchedule = status?.schedule ?? next;
      version += 1;
      return { ok: true, error: '' };
    } catch (error) {
      return { ok: false, error: failed(error) };
    }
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

  // The socket ticket of a round: with the pairing ticket of the setup, or with the client token of the saved pairing.
  prepare: async ([key], store, storage) => {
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
      const minted = await fetch(`${RELAY}/v1/tunnels/${next.route}/client-ticket`, { method: 'POST', headers: { Authorization: authorization } });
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
    return fetch(`wss://coconut-push.gumroad.workers.dev/v1/tunnels/${entry.plan.route}/client?ticket=${entry.ticket}`, {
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
    // A launch shows the last state that the phone kept until the Mac answers, also without the Mac.
    const paired = loadPairing(store);
    if (!liveState && !latest && cacheTries < 3 && paired) {
      cacheTries += 1;
      try {
        const snap = await readCache(storage, paired.route);
        cacheTries = 3;
        if (snap && !liveState && !latest) {
          liveState = fromSnapshot(snap);
          cached = true;
          version += 1;
        }
      } catch {
        // The app's storage did not answer: the next read tries again, three times in all.
      }
    }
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
      let next: Snapshot | null;
      let page: Page | null = null;
      if (!base) {
        next = (await decoded(await mac.request('GET', '/v1/state', headers('GET', read)))) as Snapshot;
      } else {
        const wait = polled === key ? 20 : 0;
        page = (await decoded(await mac.request('GET', `/v1/updates?after=${base.cursor}&wait=${wait}`, headers('GET', read), undefined, LONG_POLL))) as Page;
        // A page that does not follow the state drops it, and the next read takes the whole state again.
        next = latest === base ? applying(page, base) : null;
      }
      latest = next;
      polled = key;
      if (next && page?.documents_changed) pagesChanged += 1;
      if (next && (page?.business_changed ?? []).length > 0) businessChanged += 1;
      const teamsChanged = !teamsRead || !page || !!page.reset || !!page.team_changed || (page.team_messages_changed ?? []).length > 0
        || (page.team_directs_changed ?? []).length > 0 || (page.team_bot_directs_changed ?? []).length > 0
        || (page.team_typing_changed ?? []).length > 0;
      if (next && teamsChanged) await readTeams(mac).catch(() => undefined);
      if (next && (!page || page.reset || page.cursor !== page.after || teamsChanged)) {
        liveState = fromSnapshot(next);
        cached = false;
        unsaved = true;
        version += 1;
      }
      // The phone keeps the state at most every 10 seconds of the Mac's clock while changes stream, and what is left once
      // a read brings no change, as the Swift app writes snapshot.json.
      const at = next ? parse(next.server_time) : settingsAt;
      if (next && paired && unsaved && (at - cachedAt >= CACHE_EVERY || (page !== null && page.cursor === page.after))) {
        unsaved = false;
        cachedAt = at;
        await saveCache(storage, paired.route, next);
      }
      // The models of the Mac come with the first state, again when they changed, and at most once a minute.
      if (next && (!macCatalog || page?.settings_changed || page?.reset || at - settingsAt >= MINUTE)) await readSettings(mac, at);
      settle('');
      return status(key);
    } catch (error) {
      // A socket that ended after its round read the Mac is no fault: iOS ends it while the app is in the background,
      // and the network or the relay can end it at any time. The next round connects at once (`retryingNow`), and the
      // screens keep what they show with no banner, as the Swift app shows a lost connection as connecting
      // (TunnelConnection.State). A pairing that the Mac revoked still says so.
      const c = conn;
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
    // The agents of the person, the main agent first: the pencil of Chats starts a conversation with one of them.
    // The person can choose another main agent on this phone (You); else it is the one that the Mac marks.
    const mainId = s.projects.some((p) => p.id === chosenMain) ? chosenMain : s.mainId;
    const coconut = (p: Project): number => Number(s.chats.get(p.id)?.coconut === true);
    const agents = ordered(s).sort((a, b) => coconut(b) - coconut(a) || Number(b.id === mainId) - Number(a.id === mainId));
    // The team agents, each by its original conversation (also before its first message): in the pencil's menu a tap
    // starts a new conversation with it. A team has no chat of people.
    const people = Array.from(s.chats.values()).filter((c) => c.kind === 'direct' && !isAgentThread(c))
      .map((c): Project => ({ id: c.id, name: c.projectName, letter: c.letter, face: c.face }));
    // The agents that Ask Coconut offers before a send, for work or for the person's own things: each project of the
    // Mac other than Coconut's own, by its name, with the project of the person (`personal`) last, and then the main
    // agent, which keeps the old path of Ask Coconut. The Mac names its projects; the app knows only that key. A Mac
    // that names no project offers nothing. The demo has no projects, so it offers its agents.
    const personal = (p: Project): number => Number(projectKeys.get(p.id) === 'personal');
    const main = agents.find((p) => p.id === mainId);
    const others = s.projects.filter((p) => p.id !== mainId && (!live || projectKeys.has(p.id))).sort((a, b) => personal(a) - personal(b) || (a.name < b.name ? -1 : 1));
    const asks = others.length === 0 ? [] : main ? [...others, main] : others;
    return {
      agents,
      asks,
      // Ask Coconut never falls back to another agent: without the Coconut agent and a pick, `main` is empty.
      main: main ?? none,
      people,
      // The bar of the one bar writes to the first team agent: the files that one message to it takes.
      teamFiles: people.length > 0 ? fileLimit(people[0].id, 'direct', live) : 0,
      team: s.teamName,
      mac: live ? pairing?.macName ?? 'your Mac' : '',
      teamOnly: live && teamOnlyMac,
      connected: live && liveState !== undefined && lastError === '',
      // The Coconut conversation is always the first row; then the newest (the owner, 2026-11-30: Chats).
      // A direct chat shows once it holds talk: a card question or its tap answer makes no row.
      chats: Array.from(s.chats.values()).filter((c) => !c.archived && (c.kind !== 'direct' || c.messages.some((m) => !m.quiet))).map((c) => rowOf(s, c, at))
        .sort((a, b) => Number(b.id === s.mainId) - Number(a.id === s.mainId)
          || b.at - a.at || (a.id < b.id ? -1 : 1)),
      // A card conversation closes itself, so it is no chat that the person deleted: search finds it, and a new message
      // brings it back.
      deleted: Array.from(s.chats.values()).filter((c) => c.archived && cardTitleOf(c) === '').map((c) => rowOf(s, c, at)).sort((a, b) => b.at - a.at),
      live,
      banner,
    };
  },

  // The search of Home (OmniSearch): the chats, the cards that wait and the text messages that the phone holds, at once.
  // The messages of the Mac come with `searchMac`.
  searchPhone: async ([query, live, _version, zero]): Promise<Found> => {
    useLive = live;
    launchAt = zero;
    const s = ensure();
    const at = zeroOf(s, zero);
    const words = wordsOf(query);
    const chats = chatsFound(s, at, words);
    const cards = cardsFound(s, words);
    return { q: query, chats, cards, messages: rowsOf(s, await localHits(s, at, words), words) };
  },

  // The messages of a search with those of the Mac, 200 ms after the last key (OmniSearch.messages).
  searchMac: async ([query, live, zero]): Promise<MacFound> => {
    useLive = live;
    searchSeq += 1;
    const ask = searchSeq;
    await new Promise((done) => setTimeout(done, 200));
    if (ask !== searchSeq) return { q: '', messages: [] };
    const words = wordsOf(query);
    if (words.length === 0) return { q: query, messages: [] };
    const remote = await macHits(query);
    const s = ensure();
    const at = zeroOf(s, zero);
    return { q: query, messages: rowsOf(s, merged(s, await localHits(s, at, words), remote), words) };
  },

  // The pages of the Library whose titles have the words (OmniSearch.pages), at most 8, in the order of the Library:
  // pinned first, then the newest. A paired phone reads the list of the Mac again each time the search opens.
  searchPages: async ([query, live, opens, zero]): Promise<FoundPages> => {
    useLive = live;
    const words = wordsOf(query);
    if (words.length === 0) return { q: query, pages: [] };
    let list = demoPages;
    if (live) {
      await pageListFor(opens);
      list = pageList;
    }
    const s = ensure();
    // The demo's times are those of the fixture, moved to the launch as its chats are.
    const shift = live ? 0 : zero - parse(fx.server_time);
    const pages = list.filter((d) => rankOf(d.title, words) !== null).slice(0, 8).map((d) => foundPage(s, d, parse(d.updated_at) + shift));
    return { q: query, pages };
  },

  // Every page of the Library for Pages (LibraryView), in the order of the Library: pinned first, then the newest.
  // `GET /v1/documents` is older than the pages, so a Mac that cannot open a page still lists it.
  // Before the Mac's connection is ready, it waits for it as a write does.
  loadPages: async ([live, opens, pairs, zero]): Promise<PageList> => {
    useLive = live;
    const s = ensure();
    // The teams of the person, for a page tab of a team (its `owner`).
    const teams = () => roomsNow().filter((r) => r.state === 'active').map((r) => ({ room: r.room, name: r.name, shared: true }));
    if (!live) return { pages: demoPages.map((d) => foundPage(s, d, parse(d.updated_at) + zero - parse(fx.server_time))), error: '', loaded: true, pairs, teams: teams(), teamsError: '', teamOnly: false };
    if (teamOnlyMac) return { pages: [], error: '', loaded: true, pairs, teams: [], teamsError: '', teamOnly: true };
    for (let waited = 0; opens !== pageListOpens && !connected(); waited += CONNECT_LOOK) {
      if (waited >= CONNECT_WAIT) return { pages: [], error: lastError || 'Your Mac is not connected.', loaded: true, pairs, teams: [], teamsError: '', teamOnly: false };
      await new Promise<void>((resolve) => setTimeout(resolve, CONNECT_LOOK));
    }
    const error = await pageListFor(opens);
    if (teamOnlyMac) return { pages: [], error: '', loaded: true, pairs, teams: [], teamsError: '', teamOnly: true };
    return { pages: error ? [] : pageList.map((d) => foundPage(s, d, parse(d.updated_at))), error, loaded: true, pairs, teams: error ? [] : teams(), teamsError: error ? '' : teamRoomsError, teamOnly: false };
  },

  // A message of the open page's web view (`message=` of its iframe): what it asks, or nothing.
  readPageAsk: ([data, pageId]): PageAsk => pageAskOf(data, pageId),

  // "Ask <agent> to change this page…": the words go to the agent that wrote the page, as a link of the page sends them.
  askWriter: async ([pageId, agent, words], store, storage, native): Promise<{ ok: boolean; error: string }> => sources.actOnPage(
    [`coconut://ask/${encodeURIComponent(agent)}?text=${encodeURIComponent(words)}`, pageId], store, storage, native),

  // What a link of the app on a page asks, once the Undo of its line passed (`appLink`): words for an agent, with the
  // page as context, or the answer of a card as a tap gives it. An agent of this Mac gets the words in its
  // conversation through Ask Coconut's path, with the line that names the page. A team agent gets them in its direct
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
        const agent = (target ? agentOf(s, target) : page ? writerOf(s, page) : null) as { id: string; name: string; team: string };
        const words = (query.get('text') ?? '').trim();
        if (agent.team) {
          const direct = directWith(s, agent);
          if (!useLive) {
            // The demo's team agent gets the words in its one-to-one chat, as a send there.
            const chat = s.chats.get(direct);
            if (chat) {
              const at = newest(chat) + SECOND - (s.zero === null ? 0 : launchAt - s.zero);
              if ((await sources.queueMessage([direct, words, [], [], at, ''], store, storage, native)).id !== '') await sources.sendMessage([direct], store, storage, native);
            }
            return { ok: true, error: '' };
          }
          const about = page && page.bot_id === agent.id ? { about_document_id: page.id } : {};
          await write('POST', `/v1/team/rooms/${encodeURIComponent(agent.team)}/directs/${encodeURIComponent(agent.id)}/messages`, { text: words, ...about });
          // The one-to-one chat shows the words at once.
          await readTeams(tunnel as Tunnel).catch(() => undefined);
          if (latest) liveState = fromSnapshot(latest);
          version += 1;
          return { ok: true, error: '' };
        }
        const writer = page ? writerOf(s, page) : null;
        const told = await sources.tellMain([agent.id, words, page ? 'page' : '', page?.title ?? '', page?.key ?? '', writer?.name ?? ''], store, storage, native);
        return told.id === '' && useLive ? { ok: false, error: `Not sent to ${agent.name}. Open the conversation to try again.` } : { ok: true, error: '' };
      }
      if (ask.type === 'todo') {
        const ref = decodeURIComponent(found[2] ?? '');
        const card = cardIn(s, ref);
        const choice = (query.get('answer') ?? '').trim().toLowerCase();
        const option = card?.card.options.find((o) => o.id.toLowerCase() === choice || o.label.toLowerCase() === choice);
        // A link shows no task: only a tap on the card that shows it gives it to the agent.
        if (option?.task) return { ok: false, error: 'Open the card to approve this task.' };
        const pick = card && option ? await sources.chooseOption([card.chat.id, ref, option.id, card.card.revision], store, storage, native) : { id: '' };
        if (pick.id === '') return { ok: useLive ? false : true, error: useLive ? 'This to-do no longer takes that answer.' : '' };
        const sent = await sources.answerCard([card?.chat.id ?? '', pick.id], store, storage, native);
        return { ok: sent.ok, error: sent.ok ? '' : failures.get(ref) ?? 'The answer did not go. Open the to-do to try again.' };
      }
      return { ok: false, error: NOT_KNOWN };
    } catch (error) {
      return { ok: false, error: (error as Error).message || 'Your Mac did not take it.' };
    }
  },

  // A file of a chat with a team agent, full screen: the phone reads it from the Mac once, keeps it with the extension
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
      return { id, key: '', title: file.name, path, error: '', old: false };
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
      return page ? { id, key: '', title: page.title, path: `assets/demo/pages/${id}.html`, error: '', old: false } : pageFailed(id, '', 'This page is not in the demo.');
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
      }
      if (!page) return pageFailed(id, '', 'This page is no longer in the Library.');
      title = page.title;
      const path = `${PAGES}/${id}-${page.version}-a3.html`;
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
      return { id, key: page.key ?? '', title, path, error: '', old: false };
    } catch (error) {
      return pageFailed(id, title, (error as Error).message || 'The page did not open.');
    }
  },

  // The actions of a page (LibraryDocumentView's menu): Delete (DELETE /v1/documents/<id>, which also takes its kept
  // files off the phone), and the share with a team (PUT or DELETE
  // /v1/team/rooms/<room>/pages/<id>). Each answers why the Mac refused, in its words.
  changePage: async ([op, id, room, on], _store, storage): Promise<{ ok: boolean; error: string }> => {
    if (!useLive) {
      if (op === 'delete') demoPages = demoPages.filter((d) => d.id !== id);
      else if (op === 'share') {
        demoPages = demoPages.map((d) => (d.id !== id ? d : {
          ...d, teams: on ? [...(d.teams ?? []).filter((t) => t.room !== room), { room, name: team.name }] : (d.teams ?? []).filter((t) => t.room !== room),
        }));
      }
      return { ok: true, error: '' };
    }
    try {
      if (op === 'delete') {
        await write('DELETE', `/v1/documents/${encodeURIComponent(id)}`, {});
        // The Mac deleted it, so a kept file that does not go stays unread (tidyPages takes it later).
        try {
          const names = await storage.fs.readdir(PAGES).catch((): string[] => []);
          for (const name of names) if (name.startsWith(`${id}-`)) await storage.fs.rm(`${PAGES}/${name}`).catch(() => undefined);
        } catch { /* no folder of pages */ }
      } else if (op === 'share') await write(on ? 'PUT' : 'DELETE', `/v1/team/rooms/${encodeURIComponent(room)}/pages/${encodeURIComponent(id)}`, {});
      else return { ok: false, error: '' };
      pageListOpens = -1;
      return { ok: true, error: '' };
    } catch (error) {
      return { ok: false, error: (error as Error).message || 'Your Mac did not change the page.' };
    }
  },

  // The words of a page for the system share sheet, as the Swift app's ShareLink shares them (GET /v1/documents/<id>).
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
      const document = (await jsonOf(reply)) as { title?: string; content?: string };
      return { id, title: document.title ?? '', text: document.content ?? '', error: '' };
    } catch (error) {
      return { id, title: '', text: '', error: (error as Error).message || 'The page did not load.' };
    }
  },

  // A reaction on a message, or its removal (POST /v1/messages/<id>/reactions with `emoji` and `active`, as
  // AppStore.react). A Thumbs up or down that the person adds goes to the agent as feedback, on the Mac's side.
  reactMessage: async ([chatId, id, emoji, on]): Promise<{ ok: boolean; error: string }> => {
    const chat = ensure().chats.get(chatId);
    const m = chat?.messages.find((x) => x.id === id);
    if (chat && m && chat.kind !== 'agent') return reactInDirect(chat, m, emoji, on);
    if (!REACTIONS.includes(emoji)) return { ok: false, error: '' };
    const before = m ? reactionsOf(m) : [];
    const after = on ? [...before.filter((e) => e !== emoji), emoji] : before.filter((e) => e !== emoji);
    reacted.set(id, after);
    if (!useLive) {
      if (m) m.reactions = after;
      return { ok: true, error: '' };
    }
    try {
      const answer = (await write('POST', `/v1/messages/${encodeURIComponent(id)}/reactions`, { emoji, active: on })) as { reactions?: string[] };
      reacted.set(id, answer.reactions ?? after);
      if (m) m.reactions = answer.reactions ?? after;
      return { ok: true, error: '' };
    } catch (error) {
      reacted.delete(id);
      return { ok: false, error: (error as Error).message || 'The reaction was not confirmed. Try again.' };
    }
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
      const card = m.card ? [cardView(m.card)] : [];
      missing += photos.filter((p) => p.state === 'loading').length + card.reduce((n, c) => n + c.previews.filter((p) => p.state === 'loading').length, 0);
      // Photos that one agent sent one after another on one day are one row (TranscriptEntry.grouped).
      const last = lines[lines.length - 1];
      if (m.kind === 'photos' && previous?.kind === 'photos' && previous.from === m.from && last && dayOf(last.at) === day && time - (at + previous.at) < 15 * MINUTE) {
        lines[lines.length - 1] = { ...last, photos: [...last.photos, ...photos] };
      } else {
        // As Messages: a time in the middle above a row of a new day or after 15 quiet minutes, and rows of one side
        // close together until the other side speaks, a card or a notice comes, or a time shows.
        const stamped = day !== lastDay || !previous || time - (at + previous.at) >= 15 * MINUTE;
        const plain = (k: string): boolean => k === 'text' || k === 'photos' || k === 'activity';
        const follows = !stamped && !!last && last.mine === m.mine && plain(last.kind) && plain(m.kind);
        lines.push({
          id: m.id, kind: m.kind, mine: m.mine, author: m.author, at: time, title: m.title, body: m.body, detail: m.detail,
          failed: m.failed, startsDay: day !== lastDay, stamped, follows, newLine: read && !m.mine,
          sender: m.sender, quote: m.quote, quoteAuthor: m.quoteAuthor, photos, card,
          receipt: '', held: editable.has(m.id), reactions: reactionsOf(m), chosen: m.chosen ?? reactionsOf(m),
          // A saved text, whole (not still streaming): in a chat with a team agent one that the Mac has (`entry`), or one of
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
    // Under the last message of the person that a task held, as Messages: Read once an agent row came after it, else
    // Delivered. A Stop cancels the task that held it, and the Mac's notice of the Stop is an agent row, but no turn
    // took the message: it stays Delivered.
    const lastMine = lines.map((l) => l.mine && l.kind === 'text').lastIndexOf(true);
    const holder = lastMine >= 0 ? everHeld.get(lines[lastMine].id) : undefined;
    if (holder !== undefined) {
      const stopped = !taken.has(lines[lastMine].id) && ['cancelled', 'failed'].includes((latest?.tasks ?? []).find((t) => t.id === holder)?.status ?? '');
      const answered = !stopped && lines.slice(lastMine + 1).some((l) => !l.mine);
      lines[lastMine] = { ...lines[lastMine], receipt: answered ? 'Read' : 'Delivered' };
    }
    // The working line is the last row of a chat whose agent works.
    if (chat.run) lines.push({ ...rowDefaults, id: 'working', kind: 'status' });
    const turn: Turn = chat.run
      ? {
        running: true, startedAt: at + (chat.run.turnAt ?? chat.run.startedAt), stepAt: at + chat.run.startedAt, phase: chat.run.phase,
        writing: chat.run.phase === PHASES.writing, detail: chat.run.detail, model: modelOfChat(chat.id),
      }
      : idle;
    return {
      id: chat.id, kind: chat.kind, title: chat.label, project: chat.projectName, letter: chat.letter, face: chat.face,
      messages: lines, turn, toolbar: agent, live, missing, muted: chat.muted === true,
      canDelete: chat.kind === 'agent' && chat.id === chat.project && !chat.coconut,
      canRename: chat.kind === 'agent' && chat.renamable === true,
      // The newest card of this chat that waits for the person, which "Waiting for you" brings into view.
      waiting: [...lines].reverse().find((l) => l.kind === 'decision' && l.card.some((c) => c.pending && !c.waiting && !c.sending))?.id ?? '',
      // The newest message that came from another side and is whole: when it changes in the open chat, the phone taps.
      heard: heardOf(chat.messages)?.id ?? '', heardAt: heardOf(chat.messages)?.at ?? 0,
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
    // With the files of the chat's rows, the previews of its cards that wait, which Inbox shows also when the phone
    // does not hold their rows.
    const previews = [...decisions.values()].filter((d) => d.bot_id === id && d.status === 'pending').flatMap((d) => (d.previews ?? []).map((p) => p.artifact_id));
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

  // Opening a chat reads it: its unread count goes, and the notices of a team are seen. The New line keeps the read mark
  // that the chat opened with.
  // Delete of a chat or an agent, and its Undo or Restore: the archive of the Mac (PATCH /v1/bots/<id>), which keeps
  // everything and stops its routines. The Mac keeps a project ("Your Mac keeps Personal.") and the Coconut agent. A
  // conversation with a team agent goes by the archive of its conversation, on this Mac only.
  archiveChat: async ([id, on]): Promise<{ ok: boolean; error: string }> => {
    const s = ensure();
    const chat = s.chats.get(id);
    if (chat && hasThreads(chat)) return archiveThread(s, chat, on);
    if (!chat || chat.kind !== 'agent' || chat.coconut) return { ok: false, error: '' };
    if (useLive) {
      try {
        await write('PATCH', `/v1/bots/${id}`, { archived: on });
      } catch (error) {
        const status = (error as { status?: number }).status ?? 0;
        return { ok: false, error: status >= 400 && status < 500 ? `Your Mac keeps ${chat.label}.` : failed(error) };
      }
    }
    chat.archived = on;
    // An agent that goes leaves the pencil's menu until the next state of the Mac; one that comes back returns to it.
    if (chat.id === chat.project) {
      s.projects = s.projects.filter((p) => p.id !== id);
      if (!on) s.projects.push({ id, name: chat.label, letter: chat.letter, face: chat.face });
    }
    version += 1;
    return { ok: true, error: '' };
  },

  // A card conversation closes itself (the owner, 2026-12-01): when the person leaves it and it waits for nothing
  // (`settled`), it is archived as a Delete archives it, and a new message in it shows it again (the Mac's list). The
  // Mac's list of the agent's conversations is read once more first, so a message that came since the last read keeps
  // it open. Any other chat stays.
  closeCardChat: async ([id]): Promise<{ ok: boolean; error: string }> => {
    const s = ensure();
    const chat = s.chats.get(id);
    if (!chat || chat.archived || cardTitleOf(chat) === '' || !settled(s, chat)) return { ok: false, error: '' };
    const direct = useLive ? directOf(id) : undefined;
    if (!direct) return archiveThread(s, chat, true);
    const base = `/v1/team/rooms/${encodeURIComponent(direct.room)}/directs/${encodeURIComponent(direct.other)}`;
    // The `first` of the newest message of the conversation, also a question or an answer of a card.
    const newestNow = async (): Promise<number> => (((await jsonOf(await (tunnel as Tunnel).request('GET', `${base}/messages?limit=1&thread=${encodeURIComponent(direct.thread)}`, headers('GET')))) as { messages?: LvDirectMessage[] }).messages ?? [])
      .reduce((most, m) => Math.max(most, m.first), 0);
    let checked = 0;
    try {
      const listed = (await jsonOf(await (tunnel as Tunnel).request('GET', `${base}/threads`, headers('GET')))) as { threads?: Array<LvThread & { last_message?: { this_mac: boolean } }> };
      const t = (listed.threads ?? []).find((x) => x.id === direct.thread);
      if (!t || t.unread !== 0 || t.last_message?.this_mac !== false) return { ok: false, error: '' };
      checked = await newestNow();
    } catch {
      return { ok: false, error: '' };
    }
    const done = await archiveThread(s, chat, true);
    // A message that came between the check and the archive: the archive would hide it, so the conversation shows again.
    if (done.ok && (await newestNow().catch(() => -1)) !== checked) return archiveThread(s, chat, false);
    return done;
  },

  // Rename of an agent or of a further chat of one ("..." of its conversation): the new name shows at once everywhere
  // (`nameChat`), then goes to the Mac (`renameChat`: PATCH /v1/bots/<id> with `name`, or `chat_title` for a chat). A
  // refusal puts the old name back and says the Mac's sentence.
  nameChat: async ([id, name]): Promise<{ ok: boolean; error: string }> => {
    const s = ensure();
    const chat = s.chats.get(id);
    const to = name.trim().replace(/\s+/g, ' ');
    if (!chat || chat.kind !== 'agent' || chat.renamable !== true || to === '' || to === chat.label) return { ok: false, error: '' };
    namedFrom.set(id, chat.label);
    if (useLive) renames.set(id, to);
    relabel(s, chat, to);
    return { ok: true, error: '' };
  },
  renameChat: async ([id]): Promise<{ ok: boolean; error: string }> => {
    const s = ensure();
    const chat = s.chats.get(id);
    const before = namedFrom.get(id);
    namedFrom.delete(id);
    if (!chat || before === undefined || !useLive) return { ok: true, error: '' };
    try {
      await write('PATCH', `/v1/bots/${id}`, chat.id === chat.project ? { name: chat.label } : { chat_title: chat.label });
      return { ok: true, error: '' };
    } catch (error) {
      renames.delete(id);
      relabel(s, chat, before);
      return { ok: false, error: `Not renamed. ${failed(error)}` };
    }
  },

  markRead: async ([id, opened]) => {
    const s = ensure();
    const chat = s.chats.get(id);
    if (!chat) return { ok: false };
    markOf(chat, opened);
    // A photo that did not load gets another try.
    unloadable.clear();
    chat.unread = 0;
    if (!useLive) return { ok: true };
    try {
      const direct = directOf(id);
      if (direct) {
        const newest = direct.messages.reduce((most, m) => Math.max(most, m.first), 0);
        if (newest > 0) await write('POST', `/v1/team/rooms/${encodeURIComponent(direct.room)}/directs/${encodeURIComponent(direct.other)}/read`, { first: newest, ...threadOf(direct) });
        direct.unread = 0;
        return { ok: true };
      }
      await write('POST', `/v1/bots/${id}/read`, {});
      return { ok: true };
    } catch {
      return { ok: false };
    }
  },

  // A message of Home starts a chat with the project, titled by its words, and its agent starts a turn.
  startChat: async ([projectId, words, at, card], store, storage, native) => {
    const s = ensure();
    const agentMain = s.chats.get(projectId);
    if (agentMain && isAgentMain(agentMain)) return startThread(s, agentMain, words, at, card, store, storage, native);
    const project = s.projects.find((p) => p.id === projectId) ?? s.projects[0];
    if (!project) return { id: '' };
    s.counter += 1;
    let id = `chat-${s.counter}`;
    if (useLive) {
      let made: { id?: string } = {};
      try {
        // A Mac that takes no new chat of this agent (an older service, for an agent that is no project) answers 4xx.
        made = newChats.has(project.id) ? (await write('POST', `/v1/bots/${project.id}/chats`, { todo: false })) as { id?: string } : {};
      } catch (error) {
        const status = (error as { status?: number }).status ?? 0;
        if (status < 400 || status >= 500) {
          lastError = failed(error);
          return { id: '' };
        }
      }
      if (!made.id) {
        // Then the words go to the agent's own conversation, with no error shown.
        if ((await sources.queueMessage([project.id, words, [], [], at, ''], store, storage, native)).id === '') return { id: '' };
        return (await sources.sendMessage([project.id], store, storage, native)).ok ? { id: project.id } : { id: '' };
      }
      try {
        id = made.id;
        await write('POST', `/v1/bots/${id}/messages`, { text: words, mode: 'auto', attachment_ids: [], recipient_bot_ids: [] });
      } catch (error) {
        lastError = failed(error);
        return { id: '' };
      }
    }
    const firstAt = localAt(s, at);
    const title = words.length > 48 ? `${words.slice(0, 47).trimEnd()}…` : words;
    s.chats.set(id, {
      id, kind: 'agent', project: project.id, projectName: project.name, title: `${project.name} · ${title}`, label: title,
      letter: project.letter, face: project.face, messages: [message(`${id}-1`, 'text', true, firstAt, words)],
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
    // `_reply_reference` does, and the Mac gets the message's ID (an agent's chat) or entry (a chat with a team agent).
    // An agent's chat takes only a text message as the target (service.py, _interaction_target): words about a card
    // (the page of a question) name it in the about line instead, which the bubble shows as "About: <title>".
    const target = replyId ? chat.messages.find((m) => m.id === replyId) : undefined;
    const to = target && (chat.kind !== 'agent' || target.kind === 'text') ? target : undefined;
    const card = to ? undefined : target?.card;
    const about = card ? `\n\n${aboutLine('todo', card.title, '', chat.projectName)}` : '';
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
      // A chat with a team agent takes files only when its Mac says so (`direct_files`).
      if (files.length > 0 && directOf(chatId)?.files !== true) return { id: '' };
      sends += 1;
      const rows = [...(words === '' ? [] : [message(`out-${sends}`, 'text', true, launchAt + at, words, quoted)]),
        ...photoRow(`out-${sends}-p`, launchAt + at),
        ...others.map((f, i) => message(`out-${sends}-${i}`, 'artifact', true, launchAt + at, bytesText(f.size), { title: f.name }))];
      chat.messages = [...chat.messages, ...rows];
      // Its rows go to `outgoing` when the Mac accepts it, until a read holds it, or when it fails, so they stay with the
      // reason; a new send drops the failed ones.
      outgoing.set(chatId, accepted(chatId));
      unsent.set(chatId, { words, files, photos, at, send: { id: `out-${sends}`, rows, text: words, files: files.length, before: new Set(), went: false, states: 0, failed: false }, reply });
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
      // A message to a team agent starts its turn on its Mac. Its files go up first, one upload each, when the Mac
      // takes them (`direct_files`), and the message names them.
      try {
        if (send.files.length > TEAM_FILES) throw new Error(`A message to a team agent takes at most ${TEAM_FILES} files.`);
        const room = `/v1/team/rooms/${encodeURIComponent(direct.room)}`;
        const ids = await upload(storage, send.words, send.files, send.photos, async (fit, bytes, file) => {
          const type = fit.path !== file.path ? 'image/jpeg' : file.type;
          const made = (await write('POST', `${room}/files`, await attachmentBody({ name: fit.name, ...(type ? { type } : {}) }, 'content', bytes))) as { file?: { id?: string } };
          return made.file?.id ?? '';
        });
        const made = (await write('POST', `${room}/directs/${encodeURIComponent(direct.other)}/messages`, {
          text: send.words, ...threadOf(direct), ...(send.reply !== '' ? { reply_to: send.reply } : {}), ...(ids.length > 0 ? { files: ids } : {}),
        })) as { message?: { id?: string } };
        // The accepted message keeps its rows (`went`, with the Mac's ID) until a read of the chat holds that ID.
        if (send.send && made.message?.id) outgoing.set(chatId, [...accepted(chatId), { ...send.send, id: made.message.id, went: true }]);
      } catch (error) {
        lastError = failed(error);
        if (send.send) outgoing.set(chatId, [...accepted(chatId), send.send]);
        notSent(chatId, send.send, send.at, error);
        return { ok: false };
      }
      // The Mac has the message: a read that fails now is no failure of the send, and the next read shows it.
      await readTeams(tunnel as Tunnel).catch(() => undefined);
      if (latest) liveState = fromSnapshot(latest);
      version += 1;
      return { ok: true };
    }
    if (useLive) {
      const mine = send.send;
      try {
        if (send.files.length > MOST_FILES) throw new Error(`A message takes at most ${MOST_FILES} files.`);
        const ids = await upload(storage, send.words, send.files, send.photos, async (fit, bytes) => {
          const made = (await write('POST', '/v1/attachments', await attachmentBody({ bot_id: chatId, filename: fit.name }, 'content_base64', bytes))) as { id?: string };
          // A photo that goes keeps its copies for the Mac's file it becomes, so the chat does not load it back.
          if (made.id && IMAGE_NAME.test(fit.name)) await keepPhoto(storage, made.id.toLowerCase(), fit.path).catch(() => undefined);
          return made.id ?? '';
        });
        const task = (await write('POST', `/v1/bots/${chatId}/messages`, {
          text: send.words || ATTACHMENT_ONLY, mode: 'auto', attachment_ids: ids, recipient_bot_ids: [],
          ...(send.reply !== '' ? { reply_to_message_id: send.reply } : {}),
        })) as { id?: string };
        if (task.id) sentTasks.set(chatId, task.id);
      } catch (error) {
        notSent(chatId, mine, send.at, error);
        return { ok: false };
      }
      // The Mac has the message. A state that came while it went can show it already: then its rows go now, and
      // otherwise with the next state that shows it.
      if (mine) {
        mine.went = true;
        if (latest && shows(latest, chatId, mine)) outgoing.set(chatId, (outgoing.get(chatId) ?? []).filter((o) => o !== mine));
        showOutgoing(chatId);
      }
    }
    const s = ensure();
    const chat = s.chats.get(chatId);
    if (chat && chat.kind === 'agent' && !chat.run) chat.run = { startedAt: localAt(s, send.at), phase: PHASES.thinking, detail: '' };
    // A new message shows an archived conversation with a team agent again, as the Mac's list does.
    if (chat && hasThreads(chat)) chat.archived = false;
    return { ok: true };
  },

  stopTurn: async ([chatId]) => {
    const chat = ensure().chats.get(chatId);
    if (!chat) return { ok: false };
    if (useLive) {
      const task = running.get(chatId);
      if (!task) return { ok: false };
      try {
        await write('POST', `/v1/tasks/${task}/cancel`, {});
      } catch {
        return { ok: false };
      }
    }
    chat.run = null;
    return { ok: true };
  },

  // Edit and Delete of a message that a task holds for its next turn (the long press on its bubble), with the routes of
  // the queue of the Mac (message_queue.py). The demo makes each one here.
  editQueued: async ([chatId, id, text]) => {
    const words = text.trim();
    const { chat, held } = queuedIn(chatId, id);
    if (!chat || !held || words === '' || !changes(held)) return { ok: false };
    if (words === held.text) return { ok: true };
    if (!useLive) {
      chat.queue = chat.queue.map((h) => (h.id === id ? { ...h, text: words } : h));
      chat.messages = chat.messages.map((m) => (m.id === id ? { ...m, body: words } : m));
      return { ok: true };
    }
    return { ok: await changeQueue(chatId, held.task, 'PATCH', id, { text: words }) };
  },

  removeQueued: async ([chatId, id]) => {
    const { chat, held } = queuedIn(chatId, id);
    if (!chat || !held || !changes(held)) return { ok: false };
    if (!useLive) {
      chat.queue = chat.queue.filter((h) => h.id !== id);
      chat.messages = chat.messages.filter((m) => m.id !== id);
      return { ok: true };
    }
    return { ok: await dropQueued(chatId, held) };
  },

  // A choice on a card shows at once, with Undo, and `answerCard` sends it after the wait (AnswerUndoRow): the person
  // can take back a choice made by mistake, and nothing reaches the Mac before then. The reply names this one choice, so
  // a choice made again after an Undo goes once. The choice keeps the revision of the card as it showed (`seen`), as
  // the Decision of DecisionCard does, and the hashes of the draft and the previews of that revision: the Mac changes a
  // draft or previews only with a new revision, so a card of another revision has no hashes that the person saw, and
  // the Mac refuses its older revision (409). The demo answers at once, as AppStore.answer does in the preview, and
  // refuses a card that changed.
  chooseOption: ([chatId, ref, optionId, seen]) => {
    const s = ensure();
    // Inbox shows a card of the Mac whose row the phone does not hold: its decision gives the card.
    const mac = useLive ? decisions.get(ref) : undefined;
    const found = cardIn(s, ref) ?? (mac ? { chat: s.chats.get(chatId), card: cardOf(mac, decisions), row: '' } : null);
    const option = found?.card.options.find((o) => o.id === optionId);
    if (!found || !found.chat || !option || found.chat.id !== chatId || answers.has(ref) || found.card.status !== 'pending') return { id: '' };
    failures.delete(ref);
    if (!useLive) {
      if (found.card.revision !== seen) {
        failures.set(ref, 'This decision changed. Review it before answering.');
        return { id: '' };
      }
      found.card.status = option.answer === 'reject' ? 'rejected' : found.card.draft ? 'approved' : 'executed';
      found.card.selected = option.label;
      s.waits = s.waits.filter((w) => w.ref !== ref);
      return { id: '' };
    }
    choices += 1;
    const id = `${choices} ${ref}`;
    const same = found.card.revision === seen;
    const draftHash = same ? found.card.draftHash : '';
    const previewsHash = same ? found.card.previewsHash : '';
    // The hash of the task that the option showed: the Mac gives the agent only this text (team_asks.py).
    const taskHash = same ? option.taskHash ?? '' : '';
    // A card without options of its own takes an answer that names none.
    const named = (decisions.get(ref)?.options.length ?? 0) > 0 ? option.id : null;
    answers.set(ref, { id, option: option.id, label: option.label, answer: option.answer, optionId: named, revision: seen, draftHash, previewsHash, taskHash, sending: false, undone: false });
    return { id };
  },

  undoAnswer: ([ref]) => {
    const holding = answers.get(ref);
    if (!holding || holding.sending) return { ok: false };
    holding.undone = true;
    answers.delete(ref);
    return { ok: true };
  },

  // The answer that `chooseOption` holds goes once its Undo has passed: on the Mac with the revision of the card that
  // the person saw at the tap, and for a card with a draft or previews the hash of what the person saw (AnswerRequest),
  // which the Mac compares before it approves. A card that the agent changed since gets a refusal of the Mac, not the
  // answer, and the chat says why an answer did not go.
  answerCard: async ([_chat, choice]) => {
    const ref = choice.slice(choice.indexOf(' ') + 1);
    const holding = answers.get(ref);
    if (!holding || holding.id !== choice || holding.sending) return { ok: false };
    for (let waited = 0; waited < UNDO_WAIT; waited += 250) {
      await new Promise<void>((resolve) => setTimeout(resolve, 250));
      if (holding.undone || answers.get(ref) !== holding) return { ok: false };
    }
    holding.sending = true;
    if (!useLive) {
      answers.delete(ref);
      return { ok: false };
    }
    // The request is the one of the tap. A card that lost the option or closed during the wait gets the Mac's refusal.
    const body: Record<string, unknown> = { choice: holding.answer, revision: holding.revision, option_id: holding.optionId };
    if (holding.draftHash) body.draft_hash = holding.draftHash;
    if (holding.previewsHash) body.previews_hash = holding.previewsHash;
    if (holding.taskHash) body.task_hash = holding.taskHash;
    try {
      await write('POST', `/v1/decisions/${ref}/answer`, body);
    } catch (error) {
      answers.delete(ref);
      failures.set(ref, failed(error));
      return { ok: false };
    }
    // The answer stays until a state of the Mac shows the card answered.
    return { ok: true };
  },

  // A dismissal is no answer: the card closes, and the agent goes on without one (the X of DecisionCard). It names the
  // revision of the card as it showed (`seen`), as AppStore.updateInbox does, so the Mac refuses it for a card that the
  // agent changed since. The demo refuses in the same way.
  dismissCard: async ([chatId, ref, seen]) => {
    const s = ensure();
    const found = cardIn(s, ref);
    if (!found || found.chat.id !== chatId || answers.has(ref)) return { ok: false };
    failures.delete(ref);
    if (useLive) {
      const decision = decisions.get(ref);
      if (!decision) return { ok: false };
      try {
        await write('POST', `/v1/decisions/${ref}/inbox`, { action: 'dismiss', revision: seen });
      } catch {
        failures.set(ref, 'Dismissal not confirmed. Try again.');
        return { ok: false };
      }
      dismissed.add(ref);
      return { ok: true };
    }
    if (found.card.revision !== seen) {
      failures.set(ref, 'Dismissal not confirmed. Try again.');
      return { ok: false };
    }
    found.card.status = 'dismissed';
    s.waits = s.waits.filter((w) => w.ref !== ref);
    return { ok: true };
  },

  // Inbox: the cards that wait, one at a time (DecisionInboxView). The oldest first, and the ones that the person kept
  // for later at the end, in the order they were kept.
  loadInbox: ([live, _version, _media, zero]): Inbox => {
    useLive = live;
    launchAt = zero;
    const s = ensure();
    return { items: inboxItems(s, zeroOf(s, zero)), loaded: !live || liveState !== undefined };
  },

  // The count of the Inbox list that the person sees (`inboxItems` of app.contract), for the widget.
  shareNeedsYou: ([count], store) => {
    try {
      store.set(NEEDS_YOU, String(count));
    } catch {
      // The widget keeps its last count.
    }
    return count;
  },

  // A swipe on the top card of Inbox (InboxSwipeAction): `later` keeps it for later, at the end of the stack; `dismiss`
  // closes it without an answer. The Mac keeps either one open for 10 seconds, and Undo (`undoSwipe`) takes it back
  // with the id of the swipe (`update_inbox` in decision_inbox.py). Both name the revision of the card as it showed.
  swipeCard: async ([ref, action, seen]) => {
    const s = ensure();
    if (answers.has(ref) || (action !== 'later' && action !== 'dismiss')) return { ok: false };
    failures.delete(ref);
    const wait = s.waits.find((w) => w.ref === ref);
    if (!useLive) {
      const card = cardIn(s, ref)?.card;
      if (!card || !wait || card.status !== 'pending' || card.revision !== seen) return { ok: false };
      if (action === 'dismiss') card.status = 'dismissed';
      else wait.later = keptAt();
      lastSwipe = { ref, action, swipeId: '', revision: seen, later: 0 };
      return { ok: true };
    }
    const mac = decisions.get(ref);
    if (!mac) return { ok: false };
    let saved: LvDecision;
    try {
      saved = (await write('POST', `/v1/decisions/${ref}/inbox`, { action, revision: seen })) as LvDecision;
    } catch (error) {
      failures.set(ref, failed(error));
      return { ok: false };
    }
    Object.assign(mac, saved);
    lastSwipe = { ref, action, swipeId: saved.inbox_swipe_id ?? '', revision: saved.revision ?? seen, later: wait?.later ?? 0 };
    if (action === 'dismiss') dismissed.add(ref);
    else if (wait) wait.later = keptAt();
    return { ok: true };
  },

  undoSwipe: async ([ref]) => {
    // An Undo tapped before the Mac answered the swipe waits for that answer.
    for (let waited = 0; useLive && lastSwipe?.ref !== ref && waited < CONNECT_WAIT; waited += CONNECT_LOOK) {
      await new Promise<void>((resolve) => setTimeout(resolve, CONNECT_LOOK));
    }
    const swipe = lastSwipe;
    if (!swipe || swipe.ref !== ref) return { ok: false };
    lastSwipe = null;
    const s = ensure();
    const wait = s.waits.find((w) => w.ref === ref);
    if (!useLive) {
      const card = cardIn(s, ref)?.card;
      if (card && swipe.action === 'dismiss') card.status = 'pending';
      if (wait) wait.later = 0;
      return { ok: true };
    }
    try {
      const saved = (await write('POST', `/v1/decisions/${ref}/inbox`, { action: 'restore', revision: swipe.revision, swipe_id: swipe.swipeId })) as LvDecision;
      const mac = decisions.get(ref);
      if (mac) Object.assign(mac, saved);
    } catch (error) {
      failures.set(ref, failed(error));
      return { ok: false };
    }
    dismissed.delete(ref);
    if (wait) wait.later = 0;
    const mac = decisions.get(ref);
    if (!wait && mac && liveState) liveState.waits.push({ ref, chat: mac.bot_id, at: parse(mac.created_at) - (liveState.zero ?? 0), later: 0 });
    return { ok: true };
  },

  // Reply… of an Inbox card (DecisionReplyComposer): the person answers in words, as `replyToDecision` of the Swift app
  // does (the answer `reply` with the words as `correction`), and the card leaves Inbox. The demo puts the words in the
  // chat under a quote of the card.
  replyCard: async ([ref, words, seen]) => {
    const text = words.trim();
    if (text === '') return { ok: false, error: '' };
    const s = ensure();
    if (answers.has(ref)) return { ok: false, error: '' };
    failures.delete(ref);
    if (!useLive) {
      const found = cardIn(s, ref);
      if (!found || found.card.status !== 'pending' || found.card.revision !== seen) return { ok: false, error: 'This decision changed. Review it before answering.' };
      found.card.status = 'replied';
      s.counter += 1;
      const at = newest(found.chat);
      found.chat.messages = [...found.chat.messages, message(`${found.chat.id}-r${s.counter}`, 'text', true, Number.isFinite(at) ? at + SECOND : 0, text, {
        quote: found.card.title, quoteAuthor: found.chat.projectName, reads: true,
      })];
      return { ok: true, error: '' };
    }
    try {
      await write('POST', `/v1/decisions/${ref}/answer`, { choice: 'reply', revision: seen, correction: text });
    } catch (error) {
      failures.set(ref, failed(error));
      return { ok: false, error: failed(error) };
    }
    replied.add(ref);
    return { ok: true, error: '' };
  },

  // Ask Coconut: the words go to the main agent's one conversation through the path of a chat's Send
  // (`queueMessage`, then `sendMessage`), and the answer names the task that the Mac made for them.
  tellMain: async ([agent, said, aboutKind, aboutTitle, aboutKey, aboutAgent], store, storage, native) => {
    const s = ensure();
    const main = s.chats.get(agent);
    if (!main || said.trim() === '') return { id: '' };
    // With the thing the person looked at, one line for the agent follows the words (`aboutLine`).
    const words = aboutKind === '' ? said.trim() : `${said.trim()}\n\n${aboutLine(aboutKind, aboutTitle, aboutKey, aboutAgent)}`;
    // The words come right after the newest row of the conversation, in the times of the launch.
    const last = newest(main);
    const at = (Number.isFinite(last) ? last : 0) + SECOND - (s.zero === null ? 0 : launchAt - s.zero);
    if ((await sources.queueMessage([agent, words.trim(), [], [], at, ''], store, storage, native)).id === '') return { id: '' };
    if (!useLive) {
      // The demo's main agent passes the work to Support at once.
      const chat = s.chats.get(agent) as ChatState;
      chat.run = null;
      s.counter += 1;
      const when = newest(chat) + SECOND;
      chat.messages = [...chat.messages,
        message(`${agent}-a${s.counter}`, 'text', false, when, 'Passed to Support.'),
        message(`${agent}-h${s.counter}`, 'handoff', false, when, 'Support', { title: said.trim().split(/(?<=[.?!])\s/)[0], detail: SUPPORT })];
      unsent.delete(agent);
      demoTold = { line: 'Passed to Support.', chat: SUPPORT, done: true };
      return { id: `demo-${s.counter}` };
    }
    // The task id of this send only: a send that the Mac refuses answers no id.
    sentTasks.delete(agent);
    if (!(await sources.sendMessage([agent], store, storage, native)).ok) return { id: '' };
    return { id: sentTasks.get(agent) ?? '' };
  },

  // The one Decisions call of the one bar (docs/exact.md, "The Decisions call"; backend/coconut/decide.py): one route
  // of the Mac decides what the words want. `answer` picks an option of the card, `choose` with `care` opens the card,
  // `open` opens a place, `layout` changes the layout here. `edit`, `ask`, `choose` with `unsure`, a Mac without the
  // route (404), one without its settings file (503), any other failure and an answer that takes over DECIDE_WAIT give
  // `agent`: the words go to the agent as they are. The demo decides with its keyword matcher.
  decideWords: async ([sentence, live, screen, card, options, go, json]) => {
    const agent = { sentence, action: 'agent', reason: '', option: '', target: '', targetKind: '', json: '' };
    let d: Record<string, unknown> | null = null;
    if (!live) d = demoDecision(sentence, card, options, go);
    // The route takes 1 to 1,000 characters and a context of at most 32 KiB: longer words go to the agent at once.
    else if (sentence.length > 1000 || new TextEncoder().encode(screen + card + options + go).length > 32 * 1024) return agent;
    else {
      try {
        d = (await Promise.race([
          write('POST', '/v1/decide', { sentence, screen, card, options, go, peek: false }),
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
    const changed = await withField(live, lastArranged ?? json, (a) => layoutChange(a, str(d.element), str(d.operation)));
    if (typeof changed === 'string') return { ...agent, action, reason: changed };
    if (live) {
      try {
        await write('PUT', '/v1/arrangement', { arrangement: changed.file });
      } catch (error) {
        if (!keptHere(error)) return { ...agent, action, reason: `The layout did not change: ${failed(error)}` };
      }
    }
    undoField = { field: changed.field, before: changed.before, after: fieldOf(changed.now, changed.field) };
    rawFile = changed.file;
    lastArranged = JSON.stringify(changed.now);
    return { ...agent, action, json: lastArranged };
  },

  // The one bar, before it sends to the agent's chat: the time of the chat's newest message, in the times that
  // `loadChat` gives (`zero` is its launch), so the conversation of the bar shows only what comes after; and the words,
  // with the line of the page that the person looked at (`aboutLine`), which the person's bubble shows as "About".
  askMark: ([chatId, zero, said, title, key]) => {
    launchAt = zero;
    const s = ensure();
    const chat = s.chats.get(chatId);
    const last = chat ? newest(chat) : Number.NaN;
    // The conversation of the bar starts after this message, by its place in the chat: two messages of one second
    // stay apart, and an empty chat shows all that comes.
    const after = chat ? ([...chat.messages].reverse().find((m) => m.kind !== 'notice')?.id ?? '') : '';
    const words = title === '' ? said.trim() : `${said.trim()}\n\n${aboutLine('page', title, key, '')}`;
    return { chat: chat ? chatId : '', at: zeroOf(s, zero) + (Number.isFinite(last) ? last : 0), after, words };
  },

  // The one bar in the demo: the agent answers after a short turn, as a Mac would. The demo has no model, so the answer
  // says so. A Mac's agent answers by itself.
  demoAnswer: async ([chatId]) => {
    const chat = ensure().chats.get(chatId);
    if (useLive || !chat) return { ok: false };
    await new Promise<void>((resolve) => setTimeout(resolve, 1500));
    const s = ensure();
    s.counter += 1;
    chat.messages = [...chat.messages, message(`${chatId}-a${s.counter}`, 'text', false, newest(chat) + SECOND,
      'This is the demo, so no agent reads your words. Pair this iPhone with your Mac, and your agent answers here.', { author: chat.projectName })];
    return { ok: true };
  },

  // What happened to the words of Ask Coconut: the main agent's first answer to that task, "Passed to <agent>." when
  // its turn handed the work on, or nothing yet. `chat` is the place that the line opens.
  tellAnswer: ([task, agent, _version]): Told => {
    if (!useLive) return demoTold.done ? demoTold : { line: '', chat: agent, done: false };
    const messages = (latest?.messages ?? []).filter((m) => m.bot_id === agent && m.role !== 'user' && !m.streaming);
    const tasks = new Map((latest?.tasks ?? []).map((t) => [t.id, t]));
    const names = new Map((latest?.bots ?? []).map((b) => [b.id, b.name]));
    // The Mac can add the words to a task that already works: only rows after the person's newest words of that task
    // answer them, and none before the Mac shows those words.
    const asked = (latest?.messages ?? []).filter((m) => m.bot_id === agent && m.role === 'user' && m.task_id === task).reduce((at, m) => (m.created_at > at ? m.created_at : at), '');
    if (asked === '') return { line: '', chat: agent, done: false };
    for (const m of messages.filter((r) => r.created_at > asked)) {
      const to = (m.recipient_bot_ids ?? []).filter((id) => id !== agent);
      const owner = m.task_id ? tasks.get(m.task_id) : undefined;
      const ours = m.task_id === task || owner?.source_task_id === task || owner?.parent_task_id === task;
      if (!ours) continue;
      if (to.length > 0) return { line: `Passed to ${names.get(to[0]) ?? 'another agent'}.`, chat: owner ? chatOf(owner) : to[0], done: true };
      const text = m.kind === 'text' ? m.text.trim().split('\n')[0] : '';
      if (text !== '' && text !== '[SILENT]') return { line: text.length > 90 ? `${text.slice(0, 89)}…` : text, chat: agent, done: true };
    }
    const turn = tasks.get(task);
    return { line: '', chat: agent, done: !!turn && !['working', 'queued', 'waiting'].includes(turn.status) };
  },

  // The arrangement: the Mac's file once the connection is ready, else the copy that the phone keeps (`local`). A Mac
  // without the route answers 404: the phone keeps the arrangement and says so (`old`).
  // Without a file (the Mac has none, or the phone keeps none for the demo or a Mac without the route) the app shows
  // the default and keeps no copy of it. Before the Mac answers it shows the phone's copy.
  loadArrangement: async ([live, _round, local]): Promise<Layout> => {
    useLive = live;
    const kept = (where: string, none: boolean): Layout => (none ? layoutOf(defaultArrangement(), where, true) : layoutOf(parsedOf(local), where));
    // The Mac did not answer: the phone shows its copy. Without a copy it shows the default but keeps no copy of it, so
    // the Mac's answer at a later load still decides (a Mac for a team only starts the phone with one bar).
    const unanswered = (): Layout => (filedJson(local) ? kept(macArranges ? 'mac' : 'old', false) : { ...kept(macArranges ? 'mac' : 'old', false), json: '' });
    if (!live) return kept('phone', !filedJson(local));
    for (let waited = 0; !connected(); waited += CONNECT_LOOK) {
      if (waited >= CONNECT_WAIT) return unanswered();
      await new Promise<void>((resolve) => setTimeout(resolve, CONNECT_LOOK));
    }
    try {
      const reply = await (tunnel as Tunnel).request('GET', '/v1/arrangement', headers('GET'));
      macArranges = reply.status !== 404;
      if (reply.status === 404) return kept('old', !filedJson(local));
      // A Mac for a team only keeps no layout: the phone keeps it, and starts with one bar, which has the team's agent.
      if (reply.status === 503 && codeOf(reply) === 'team_only') {
        teamOnlyMac = true;
        return filedJson(local) ? kept('phone', false) : layoutOf({ ...defaultArrangement(), oneBar: true }, 'phone');
      }
      if (reply.status !== 200) return unanswered();
      const body = (await jsonOf(reply)) as { arrangement?: unknown; error?: unknown };
      // A file that the Mac cannot read is not a missing file: no starting layout replaces it.
      if (typeof body.error === 'string') return unanswered();
      lastArranged = null;
      const file = body.arrangement ?? null;
      rawFile = filed(file) ? (file as Record<string, unknown>) : null;
      return filed(file) ? layoutOf(arrangementOf(file), 'mac') : layoutOf(defaultArrangement(), 'mac', true);
    } catch {
      return unanswered();
    }
  },

  // The three pages of the business (Grow, Support, Ship): the to-dos with their lists, the figures and the lines of
  // the reports. Before the Mac's connection is ready it waits for it as a write does; a route that fails leaves its
  // figures as dashes and says why. The demo shows made-up figures.
  // It reads again when the Mac says the to-dos, a report or the support mail changed, after a new pairing, and every ten
  // minutes.
  loadBusiness: async ([live, _business, _pairs, _tick, zero]): Promise<Business> => {
    useLive = live;
    if (!live) return demoBusiness(zero);
    for (let waited = 0; !connected(); waited += CONNECT_LOOK) {
      if (waited >= CONNECT_WAIT) return { todos: [], finance: [], support: [], waiting: [], queue: [], volume: [], buckets: [], closers: [], resolved: 0, median: '—', p90: '—', financeLate: 0, supportLate: 0, error: lastError || 'Your Mac is not connected.', loaded: true, repository: '', closes: false };
      await new Promise<void>((resolve) => setTimeout(resolve, CONNECT_LOOK));
    }
    const get = async (path: string): Promise<Record<string, unknown> | null> => {
      try {
        const reply = await (tunnel as Tunnel).request('GET', path, headers('GET'));
        if (reply.status !== 200) return null;
        return rec(await jsonOf(reply));
      } catch {
        return null;
      }
    };
    const [todos, overview, support, csat] = await Promise.all([
      get('/v1/todos'), get('/v1/business/reports/overview'), get('/v1/business/reports/support'), get('/v1/support/csat'),
    ]);
    const names = new Map(list(todos?.people).filter((p) => typeof p.login === 'string' && typeof p.name === 'string' && p.name !== '')
      .map((p) => [String(p.login).toLowerCase(), String(p.name)]));
    const o = rec(overview?.data);
    const missing = [todos ? '' : 'to-dos', overview ? '' : 'finance', support ? '' : 'support'].filter((m) => m !== '');
    if (todos) {
      todoFiles.clear();
      for (const t of list(todos.items)) {
        if (typeof t.file === 'string' && typeof t.sha === 'string') todoFiles.set(num(t.number), { file: t.file, sha: t.sha });
      }
    }
    return {
      todos: list(todos?.items).map((t) => todoOf(t, names)),
      repository: String(todos?.repository ?? ''),
      closes: todos !== null && todos.source !== 'gumclaw' && String(todos.repository ?? '') !== '',
      finance: financeTiles(o),
      support: supportTiles(rec(support?.data), csat ?? {}),
      waiting: waitingOf(rec(support?.data), zero),
      ...supportDetail(rec(support?.data)),
      financeLate: num(rec(o.risk).past_sla),
      supportLate: num(rec(o.support).gumroad_past_sla),
      error: missing.length > 0 ? `Your Mac did not answer for ${missing.join(', ')}.` : '',
      loaded: true,
    };
  },

  // Mark as done and Won't do in the hold menu of a to-do: the Mac closes its issue as completed or as not planned, as
  // the menu of the page of a to-do does (GitHubItemView.setState, PATCH /v1/github/item), and forgets its list of the
  // to-dos, so the next read leaves the row out. A blocker file of an agent gets the answer at its end instead
  // (PATCH /v1/todos), and waits for its agent with no row. The demo closes nothing and answers at once.
  closeTodo: async ([repository, number, reason, live]) => {
    if (!live) return { number, ok: true, error: '' };
    const file = todoFiles.get(number);
    try {
      if (file) await write('PATCH', '/v1/todos', { file: file.file, sha: file.sha, reason });
      else await write('PATCH', '/v1/github/item', { repository, number, state: 'closed', reason });
      return { number, ok: true, error: '' };
    } catch (error) {
      return { number, ok: false, error: failed(error) };
    }
  },

  // A change of the arrangement (`arranged`), written whole to the Mac. The answer is the new file, which the phone
  // keeps too; a change that is not allowed, or that the Mac refuses, keeps the file as it was and says why.
  changeArrangement: async ([op, x, y, json, live]) => {
    // Changes go one after another, so each one builds on the file that the last one wrote.
    const base = lastArranged ?? json;
    // The one bar and the Undo of a sentence change one field. Undo changes it back only while it holds what this phone
    // wrote.
    const undo = undoField;
    const one = op === 'oneBar' || op === 'restore'
      ? await withField(live, base, (a) => (op === 'oneBar' ? arrangementOf({ ...a, oneBar: x === 'on' })
        : undo && fieldOf(a, undo.field) === undo.after ? arrangementOf({ ...a, [undo.field]: undo.before }) : 'Your layout changed since, so nothing was undone.'))
      : null;
    if (typeof one === 'string') return { json: base, error: one };
    const next = one ? one.now : arranged(parsedOf(base), op, x, y);
    if (!next) return { json: base, error: op === 'remove' ? 'The last tab stays.' : op === 'rename' && y.trim().length > NAME_MOST ? `A tab's name has at most ${NAME_MOST} letters.` : op === 'add' ? 'The tab bar holds four tabs and Search.' : '' };
    const text = JSON.stringify(next);
    const file = one ? one.file : next;
    if (live) {
      try {
        await write('PUT', '/v1/arrangement', { arrangement: file });
        macArranges = true;
      } catch (error) {
        if (!keptHere(error)) return { json: base, error: failed(error) };
        macArranges = false;
      }
    }
    rawFile = file as unknown as Record<string, unknown>;
    undoField = null;
    lastArranged = text;
    return { json: text, error: '' };
  },

  // Save of Edit draft (MessageDraftEditor, AppStore.editDraft): the Mac keeps the new message of a card that waits,
  // with a new revision and draft hash, which Send then names (`answerCard`). Save names the revision of the card when
  // the sheet opened (`opened`), not the one of the newest state, so the Mac refuses a card that the agent changed
  // since (409). A Save that the Mac takes changes the draft that the sheet showed, and Via stays as the sheet showed
  // it. From and Reply to change only where the draft has them, and a Subject that the draft lacked goes only when the
  // person wrote one. The demo changes the card in memory, as the preview does, and refuses a card that changed.
  saveCardDraft: async ([chatId, ref, opened, from, to, replyTo, subject, body]) => {
    const changed = 'This draft changed. Open it again before editing.';
    const found = cardIn(ensure(), ref);
    const draft = found?.card.draft;
    if (!found || !draft || found.chat.id !== chatId || found.card.status !== 'pending' || answers.has(ref)) return { ok: false, error: changed };
    if (to.trim() === '' || body.trim() === '') return { ok: false, error: '' };
    if (!useLive) {
      if (found.card.revision !== opened) return { ok: false, error: changed };
      found.card.draft = { via: draft.via, from: draft.from !== '' ? from : draft.from, to, replyTo: draft.replyTo !== '' ? replyTo : draft.replyTo, subject, body };
      found.card.revision += 1;
      return { ok: true, error: '' };
    }
    const decision = decisions.get(ref);
    if (!decision?.draft) return { ok: false, error: changed };
    const next: RawDraft = { channel: decision.draft.channel, recipient: to, body };
    if (decision.draft.sender != null) next.sender = from;
    if (decision.draft.reply_to != null) next.reply_to = replyTo;
    if (decision.draft.subject != null || subject !== '') next.subject = subject;
    let saved: LvDecision;
    try {
      saved = (await write('POST', `/v1/decisions/${ref}/draft`, { revision: opened, draft: next })) as LvDecision;
    } catch (error) {
      return { ok: false, error: failed(error) };
    }
    // The card shows the new message at once, and Send names its revision and hash, until the Mac's next state.
    Object.assign(decision, saved);
    const fresh = cardOf(decision, decisions);
    found.card.draft = fresh.draft;
    found.card.revision = fresh.revision;
    found.card.draftHash = fresh.draftHash;
    return { ok: true, error: '' };
  },

  // Model and Effort change the model and the effort of every chat, as ModelChoice of the Swift app does: on the
  // Mac with PUT /v1/settings/model, in the demo in the fixture's catalog. A new model takes its own default effort.
  setModel: async ([chatId, key]) => {
    const catalog = catalogNow();
    const model = catalog?.models.find((m) => keyOf(m) === key);
    if (!catalog || !model) return { ok: false };
    return choose(catalog, chatId, { model: model.id, provider: model.provider, reasoning_effort: null });
  },

  setEffort: async ([chatId, effort]) => {
    const catalog = catalogNow();
    if (!catalog || !(entryOf(catalog, catalog.default)?.reasoning_efforts ?? []).includes(effort)) return { ok: false };
    return choose(catalog, chatId, { model: catalog.default.model, provider: catalog.default.provider, reasoning_effort: effort });
  },
};
export const answer: Answer = (source, args, store, storage, native) => sources[source](args, store, storage, native);
