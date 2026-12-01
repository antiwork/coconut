import SwiftUI

/// Two tabs of the iPhone, and the page that the row Archived of Chats opens. Product has the rules that breach for the
/// agents and the cards that wait, then its to-dos, the issues of gumroad-private with the label product
/// (TodoLists.swift), and the open pull requests (ProductWork). Chats is one list of one level (the person, 2026-12-01:
/// "let's remove the folders it adds too much hiding. On telegram and others one level seems to work fine."): Working
/// with the chats that work, Pinned, Unread, then a section for each project, the chats with people, the agents of an
/// earlier release and Personal at the bottom, each title over all its chats, and Archived, which opens its chats on a
/// page of their own (ArchivedChatsRow, ChatList.tree), with the message box under the list (NewChatBar). Its top
/// right has the filter (ChatsFilterMenu), whose Unreads shows only Working, Pinned and Unread, and beside it the grid
/// of the agents that work (ChatGrid).
struct HomeLaunchView: View {
    /// What the view shows: Product, Chats, or the chats of one section on a page, Archived, which its row opens.
    enum Part: Equatable { case product, chats, section(ChatSectionRoute) }
    var part = Part.chats
    /// What the field at the top of Chats searches (OmniSearch). Chats lists its hits in place of its rows.
    var query = ""
    @Environment(AppStore.self) private var store
    /// The filter at the top right of Chats, Unreads (ChatsFilterMenu). The phone keeps it.
    @AppStorage(ChatsFilterMenu.unreadsKey) private var unreadsOnly = false
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @Environment(\.pushRoute) private var pushRoute
    @Environment(\.openURL) private var openURL
    /// Opens the place of a row of Needs attention, or the cards that wait.
    let open: (HomeTarget) -> Void
    @ScaledMetric(relativeTo: .title3) private var todoIconWidth = 24
    /// The reports of the product work as they loaded here. A demo has no copy in the store (businessReports).
    @State private var productReports: [String: BusinessReport] = [:]
    @State private var productError: String?
    /// The messages that have the words of the search, of the phone and then of the Mac.
    @State private var messageHits: [OmniSearch.MessageHit] = []
    /// The search whose messages came from the Mac too. Until then an empty search says nothing.
    @State private var searchedQuery = ""

    var body: some View {
        switch part {
        case .product: productList
        case .chats: chatList(sections)
        case .section(let route): sectionList(route, section: sections.first { $0.id == route.id })
        }
    }

    /// The sections of Chats (ChatList.sections). The page of a section shows the chats of its section.
    private var sections: [ChatListSection] {
        ChatList.sections(bots: store.bots, latest: store.chatSummaries.newestActivity,
                          rooms: store.shownTeamRooms, local: store.newestLocalMessages)
    }

    private var productList: some View {
        let pulls = ProductWork.pulls(productReport("engineering")?.data)
        return ScrollViewReader { proxy in
            List {
                attention
                // The to-dos of Product, which its badge counts (TodoCounts). They have no title, as on Grow and
                // Support: the rows say what they are (TodoTile). The cards and the alerts of the agents above
                // them are no to-dos of gumroad-private, so they add nothing to the count.
                TodoIssueRows(area: .product)
                // The pull requests are the state of the product, not to-dos. A section without rows does not show.
                if !pulls.isEmpty {
                    productHeader("Pull requests", count: pulls.count)
                    ForEach(pulls) { productRow($0) }
                }
                if let productError {
                    BoardLoadNotice(message: productError) { Task { await loadProductWork() } }
                        .padding(.vertical, BoardStyle.Space.l)
                        .accessibilityIdentifier("product-work-error")
                        .homeRow()
                }
                Color.clear.frame(height: 1).id(Self.productEnd).homeRow()
            }
            .listStyle(.plain)
            .scrollContentBackground(.hidden)
            .environment(\.defaultMinListRowHeight, 0)
            .contentMargins(.top, BoardStyle.Space.l, for: .scrollContent)
            .contentMargins(.bottom, BoardStyle.Space.xl, for: .scrollContent)
            .background(BoardStyle.paper)
            // A pull puts the keyboard of the message box away, as on Chats and the dashboards (DashboardPage).
            .scrollDismissesKeyboard(.interactively)
            // A screenshot of the end of the page starts the app with `--bottom` (PreviewLaunch).
            .task {
                guard PreviewLaunch.startsAtBottom else { return }
                for wait in [1.0, 2, 3] {
                    try? await Task.sleep(for: .seconds(wait))
                    proxy.scrollTo(Self.productEnd, anchor: .bottom)
                }
            }
        }
        .navigationTitle("Product")
        .task(id: "\(store.connection)/\(store.businessChanges)") { await loadProductWork() }
        // No + in the bar, as on Grow and Support: agents add the to-dos of the three lists.
        // The root of the app loads the to-dos and the overview for the counts of the tabs (CoconutHome), so a pull only
        // loads them again.
        .refreshable {
            await store.reconnect()
            await store.loadTodoIssues(fresh: true)
            await store.loadBusinessAttention()
            await loadProductWork()
        }
    }

    private static let productEnd = "product-end"

    private func productReport(_ key: String) -> BusinessReport? { store.businessReports[key] ?? productReports[key] }

    /// Loads the reports of the product work. The first failure shows under the rows, with the one way to try again.
    private func loadProductWork() async {
        var failure: String?
        for key in ProductWork.reports {
            do {
                let report = try await store.businessReport(key)
                guard !Task.isCancelled else { return }
                productReports[key] = report
            } catch is CancellationError { return }
            catch { failure = failure ?? error.localizedDescription }
        }
        guard !Task.isCancelled else { return }
        productError = failure
    }

    /// The title of a section of the product work, as the title of a BoardSection.
    private func productHeader(_ title: String, count: Int) -> some View {
        HStack(spacing: BoardStyle.Space.s) {
            Text(title).font(.subheadline.weight(.semibold)).foregroundStyle(.secondary)
            CountPill(count: count)
            Spacer(minLength: 0)
        }
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
        .padding(.top, BoardStyle.Space.xl).padding(.bottom, BoardStyle.Space.xs)
        .homeRow()
    }

    /// An issue or a pull request. A tap opens it in Coconut (GitHubItemView): the stack opens the link of GitHub as a
    /// page of its own (stackRoutes), never in the browser.
    private func productRow(_ item: ProductWork.Item) -> some View {
        Button { if let url = item.url { openURL(url) } } label: {
            HStack(spacing: BoardStyle.Space.m) {
                Image(systemName: item.symbol)
                    .font(.title3)
                    .foregroundStyle(item.tint)
                    .frame(width: todoIconWidth)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: BoardStyle.Space.xs) {
                    Text(item.title).font(.body).foregroundStyle(.primary)
                        .lineLimit(dynamicTypeSize.isAccessibilitySize ? nil : 2)
                    Text(item.detail).font(.subheadline).foregroundStyle(.secondary).lineLimit(1)
                }
                Spacer(minLength: 0)
                if let change = item.change {
                    HStack(spacing: BoardStyle.Space.xs) {
                        Text(change.additions).foregroundStyle(BoardStyle.positive)
                        Text(change.deletions).foregroundStyle(BoardStyle.attention)
                    }
                    .font(.caption.weight(.medium)).monospacedDigit().lineLimit(1)
                }
            }
            .frame(minHeight: 44, alignment: .leading)
            .padding(.vertical, BoardStyle.Space.m)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(BoardStyle.paper)
            .contentShape(Rectangle())
        }
        .buttonStyle(HomePressStyle())
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("product-" + item.id)
        .homeRow()
    }

    /// The list of Chats, one level (the person, 2026-12-01: "let's remove the folders it adds too much hiding. On
    /// telegram and others one level seems to work fine."): the title of each section over all its chats, as the
    /// sections of the sidebar of Slack, and nothing folds. It replaced a tree whose rows folded their chats (the
    /// person, 2026-11-25: "Everything should be nested"), with Load more for the chats that did not work. Working
    /// comes first (the person, 2026-12-01: "Working can not be a filter remove that button from there and just make
    /// it a section at top"), with every chat that works or whose card waits for the person (AppStore.chatWorks), so a
    /// chat that a Send of the message box starts shows at the top. Pinned follows, with the chats that the person
    /// pinned: a swipe to the right on any chat pins it, as in Messages and Telegram (the person: "Don't see a
    /// way to pin a chat to the top of list"). Unread follows (the person, 2026-11-25: "Put unread chats at top"),
    /// with every other chat with an unread message, newest activity first. Then a section for each project, Coconut
    /// first, the chats with people, the agents of an earlier release, and Personal at the bottom (the person,
    /// 2026-11-25: "Sections by project and personal agents at bottom"). Each chat shows once (ChatList.tree): in
    /// Working while it works, else in Pinned, else in Unread until the person reads it, else in its section. A title
    /// does not count its chats (the person, 2026-11-26: "Don't need counts of chats stressful"). Archived is the last
    /// row and opens its chats on a page of their own (the person: "Archived should be behind a tap just one row with
    /// number at bottom of chats"), as Archived Chats of Telegram. The list has no tabs or filters inside it, because
    /// the person found that nobody taps them (2026-11-24), and a chat archives itself after the time that You sets
    /// (AutoArchiveMenu, 14 hours unless the person picks another), so the list holds the real work. The top right has
    /// the filter (ChatsFilterMenu) and the grid of the agents that work (ChatGridButton). The filter's Unreads (the
    /// person, 2026-11-27: "Starred and only show unread option. Mirror slack almost exactly") shows Working, Pinned
    /// and Unread alone, as Slack shows "Unreads only" along with everything the person pinned, and says so when no
    /// chat is unread. Working stays, because a pinned chat that works is there and not in Pinned.
    private func chatList(_ sections: [ChatListSection]) -> some View {
        let now = Date.now
        let tree = ChatList.tree(sections, latest: store.chatSummaries.newestActivity) { works($0, at: now) }
            .filter { !unreadsOnly || [.working, .pinned, .unread].contains($0.kind) }
        let words = OmniSearch.words(query)
        // A list, not a stack, so that a row of a chat has the swipe of the system: swipe left to archive.
        return List {
            if !words.isEmpty {
                searchRows(words)
            } else {
                if sections.isEmpty {
                    Text("No chats yet.")
                        .font(.subheadline).foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity).padding(.vertical, BoardStyle.Space.xxl)
                        .accessibilityIdentifier("chats-empty")
                        .homeRow()
                }
                ForEach(tree) { section in
                    if section.kind == .archived {
                        // Archived opens a page, so its chats never show here.
                        ArchivedChatsRow(title: section.title) { pushRoute?(ChatSectionRoute(section)) }
                            .homeRow()
                    } else {
                        ChatSectionHeader(title: section.title, id: section.id, first: section.id == tree.first?.id)
                            .id(section.id)
                            .homeRow()
                        ForEach(section.items) { item in chatRow(item, in: section) }
                    }
                }
                // Under Working and Pinned while no chat is unread, so the filter does not read as a list that lost
                // its chats. A chat of Working can be unread, so the line looks at every row.
                if unreadsOnly && !sections.isEmpty && !tree.contains(where: { $0.items.contains { $0.unreadCount > 0 } }) {
                    Text("All caught up.")
                        .font(.subheadline).foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity).padding(.vertical, BoardStyle.Space.xxl)
                        .accessibilityIdentifier("chats-unreads-empty")
                        .homeRow()
                }
            }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .environment(\.defaultMinListRowHeight, 0)
        .contentMargins(.top, BoardStyle.Space.s, for: .scrollContent)
        .contentMargins(.bottom, BoardStyle.Space.xl, for: .scrollContent)
        .background(BoardStyle.paper)
        .overlay {
            if !words.isEmpty && searchedQuery == query && searchIsEmpty(words) {
                ContentUnavailableView.search(text: query).accessibilityIdentifier("search-empty")
            }
        }
        // On the list and not on the rows of the search: a modifier of a group of rows goes to each row.
        .task(id: query) {
            if await OmniSearch.messages(query, in: store, show: { messageHits = $0 }) { searchedQuery = query }
        }
        .navigationTitle(unreadsOnly ? "Unreads" : "Chats")
        .toolbar {
            #if os(iOS)
            // You, the person and the settings, behind the face of the person, as at the top of Slack. The face shows
            // without the glass of the bar, as a face does.
            if #available(iOS 26.0, *) {
                ToolbarItem(placement: .topBarLeading) { YouButton() }
                    .sharedBackgroundVisibility(.hidden)
            } else {
                ToolbarItem(placement: .topBarLeading) { YouButton() }
            }
            #endif
            // One tap reads every chat, as Read All in Telegram. It shows while a chat of the list has an unread
            // count, as an icon, so the small title keeps its room in the bar.
            if sections.contains(where: { $0.items.contains { $0.unreadCount > 0 } }) {
                ToolbarItem(placement: .primaryAction) {
                    MarkAllReadButton(iconOnly: true).accessibilityIdentifier("chats-mark-all-read")
                }
            }
            ToolbarItem(placement: .primaryAction) { ChatsFilterMenu(unreads: $unreadsOnly) }
            ToolbarItem(placement: .primaryAction) { ChatGridButton() }
        }
        .refreshable { await store.reconnect() }
        // The message box under the list gives the keyboard back when the list moves.
        .scrollDismissesKeyboard(.interactively)
        // A new chat shows in Working at the top while it works, and the list scrolls to it.
        .modifier(NewChatReveal())
    }

    /// The chats of one section on a page of their own: Archived, newest first, which its row at the bottom of Chats
    /// opens (ArchivedChatsRow), while every other section shows its chats under its title. Each row is the row of a
    /// chat: a tap opens the chat, and a swipe to the left offers Unarchive, which takes the chat back to its section,
    /// and Mute. A message of the person brings a chat back too (agent_chats.py). The page keeps its title when its
    /// last chat leaves.
    private func sectionList(_ route: ChatSectionRoute, section: ChatListSection?) -> some View {
        List {
            if let section {
                ForEach(section.items) { item in chatRow(item, in: section) }
            } else {
                Text(route.isArchived ? "No archived chats." : "No chats.")
                    .font(.subheadline).foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity).padding(.vertical, BoardStyle.Space.xxl)
                    .accessibilityIdentifier(route.isArchived ? "archived-empty" : "chat-section-empty")
                    .homeRow()
            }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .environment(\.defaultMinListRowHeight, 0)
        .contentMargins(.top, BoardStyle.Space.s, for: .scrollContent)
        .contentMargins(.bottom, BoardStyle.Space.xl, for: .scrollContent)
        .background(BoardStyle.paper)
        .navigationTitle(route.title)
        .refreshable { await store.reconnect() }
    }

    /// One chat of a list. The title of a project names the project, so a further chat of the project shows its own
    /// title (ChatListSection.title). Working, Pinned and Unread name the agent too (Bot.listName). A pinned chat
    /// shows its pin only outside Pinned, whose title already says it, as a pinned page of the Library does
    /// (Tastelint on #592).
    @ViewBuilder
    private func chatRow(_ item: ChatListItem, in section: ChatListSection?) -> some View {
        let inPinned = section?.kind == .pinned
        switch item {
        case .bot(let bot):
            BotContactRow(bot: bot, title: section?.title(of: bot) ?? bot.listName,
                          pinned: ChatList.isPinned(bot) && !inPinned)
                .padding(.vertical, BoardStyle.Space.m)
                .background(BoardStyle.paper)
                .modifier(ChatDeckRow(botId: bot.id) {
                    pushRoute?(ConversationRoute(botId: bot.id))
                })
                .accessibilityIdentifier(ChatList.isCoconut(bot) ? "coconut-chat" : "bot-conversation-\(bot.id)")
                .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                    // A project stays, and so does the Coconut chat (Bot.canRemove). An archived chat offers
                    // Unarchive in the same place. Pin or Unpin is here too, because the person looks for it in
                    // this menu, and a swipe to the right still gives it alone.
                    if bot.canRemove { archiveButton(bot) }
                    muteButton(bot)
                    if ChatList.canPin(bot) { pinButton(bot) }
                }
                .swipeActions(edge: .leading, allowsFullSwipe: true) {
                    if ChatList.canPin(bot) { pinButton(bot) }
                }
                .homeRow()
        case .team, .direct, .botDirect:
            // A team chat has Pin and Mute in its menu, and on its swipes as an agent chat has them: Pin alone to the
            // right, and to the left Mute for a named chat, then Pin. The Team screen has the leave action.
            if let chat = item.chat {
                Button {
                    pushRoute?(TeamChatRoute(chat: chat))
                } label: {
                    PeopleRow(item: item, pinMark: item.isPinnedChat && !inPinned)
                        .padding(.vertical, BoardStyle.Space.m)
                        .background(BoardStyle.paper)
                        .contentShape(Rectangle())
                        .modifier(TeamChatMuteMenu(item: item))
                }
                    .buttonStyle(HomePressStyle())
                    .accessibilityIdentifier(Self.identifier(chat))
                    .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                        if let mute = TeamChatMute.listAction(item) { teamMuteButton(mute) }
                        if let pin = TeamChatPin.listAction(item) { teamPinButton(pin) }
                    }
                    .swipeActions(edge: .leading, allowsFullSwipe: true) {
                        if let pin = TeamChatPin.listAction(item) { teamPinButton(pin) }
                    }
                    .homeRow()
            }
        }
    }

    /// The hits of a search of Chats (OmniSearch): the chats by their names, the to-dos, the pages and the cards
    /// that wait, then the messages that have the words, newest first. A group without hits does not show. A row
    /// opens its place on the stack of Chats, and a message opens its chat at the message.
    @ViewBuilder
    private func searchRows(_ words: [String]) -> some View {
        let chats = OmniSearch.chats(words, in: store)
        let todos = OmniSearch.todos(words, in: store)
        let pages = OmniSearch.pages(words, in: store)
        let cards = OmniSearch.cards(words, in: store)
        let first = [(chats.isEmpty, "Chats"), (todos.isEmpty, "To-dos"), (pages.isEmpty, "Pages"),
                     (cards.isEmpty, "Cards"), (messageHits.isEmpty, "Messages")].first { !$0.0 }?.1
        if !chats.isEmpty {
            searchHeader("Chats", first: first == "Chats")
            ForEach(chats) { item in chatRow(item, in: nil) }
        }
        if !todos.isEmpty {
            searchHeader("To-dos", first: first == "To-dos")
            let repository = store.todoIssues?.repository ?? "antiwork/gumroad-private"
            ForEach(todos) { todo in
                searchRow(symbol: todo.symbol, tint: todo.tint, title: todo.title,
                          detail: OmniSearch.detail(of: todo)) {
                    pushRoute?(todo.route(in: repository))
                }
                .accessibilityIdentifier("search-todo-\(todo.number)")
            }
        }
        if !pages.isEmpty {
            searchHeader("Pages", first: first == "Pages")
            ForEach(pages) { page in
                searchRow(symbol: page.symbol, tint: .secondary, title: page.title,
                          detail: OmniSearch.owner(page.botId, in: store) ?? "Library") {
                    pushRoute?(DocumentRoute(id: page.id))
                }
                .accessibilityIdentifier("search-page-\(page.id)")
            }
        }
        if !cards.isEmpty {
            searchHeader("Cards", first: first == "Cards")
            ForEach(cards) { card in
                searchRow(symbol: OmniSearch.cardSymbol, tint: BoardStyle.attention, title: card.title,
                          detail: OmniSearch.owner(card.botId, in: store) ?? "Waiting") {
                    pushRoute?(store.decisionChatRoute(for: card))
                }
                .accessibilityIdentifier("search-card-\(card.id)")
            }
        }
        if !messageHits.isEmpty {
            searchHeader("Messages", first: first == "Messages")
            let continued = OmniSearch.continued(messageHits)
            ForEach(messageHits) { hit in messageRow(hit, words: words, continued: continued.contains(hit.id)) }
        }
    }

    /// Nothing matches the words: no name, and no message on the phone or the Mac.
    private func searchIsEmpty(_ words: [String]) -> Bool {
        messageHits.isEmpty && OmniSearch.chats(words, in: store, limit: 1).isEmpty
            && OmniSearch.todos(words, in: store, limit: 1).isEmpty && OmniSearch.pages(words, in: store, limit: 1).isEmpty
            && OmniSearch.cards(words, in: store, limit: 1).isEmpty
    }

    /// The title of a group of hits, in the quiet color of a title. The first starts close under the field.
    private func searchHeader(_ title: String, first: Bool) -> some View {
        Text(title)
            .font(.subheadline.weight(.semibold))
            .foregroundStyle(.secondary)
            .lineLimit(1)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.top, first ? BoardStyle.Space.s : BoardStyle.Space.l)
            .padding(.bottom, BoardStyle.Space.s)
            .background(BoardStyle.paper)
            .accessibilityAddTraits(.isHeader)
            .accessibilityIdentifier("search-section-" + title.lowercased())
            .homeRow()
    }

    /// A to-do, a page or a card of the search, as a row of a to-do list (TodoIssueRows).
    private func searchRow(symbol: String, tint: Color, title: String, detail: String,
                           action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: BoardStyle.Space.m) {
                Image(systemName: symbol).font(.title3).foregroundStyle(tint).frame(width: todoIconWidth)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: BoardStyle.Space.xs) {
                    Text(title).font(.body).foregroundStyle(.primary)
                        .lineLimit(dynamicTypeSize.isAccessibilitySize ? nil : 2)
                    Text(detail).font(.subheadline).foregroundStyle(.secondary).lineLimit(1)
                }
                Spacer(minLength: 0)
            }
            .frame(minHeight: 44, alignment: .leading)
            .padding(.vertical, BoardStyle.Space.m)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(BoardStyle.paper)
            .contentShape(Rectangle())
        }
        .buttonStyle(HomePressStyle())
        .accessibilityElement(children: .combine)
        .homeRow()
    }

    /// A message of the search: the chat and the day, then the words around the match with the words in bold. A
    /// message in the chat of the row above shows only its words and its day. A tap opens the chat at the message.
    private func messageRow(_ hit: OmniSearch.MessageHit, words: [String], continued: Bool) -> some View {
        Button {
            pushRoute?(ConversationRoute(botId: hit.botId, messageId: hit.id))
        } label: {
            Group {
                if continued {
                    HStack(alignment: .firstTextBaseline, spacing: BoardStyle.Space.l) {
                        snippet(of: hit, words: words)
                        if let date = hit.createdAt.apiDate {
                            CompactAgeLabel(date: date).font(.footnote.monospacedDigit()).foregroundStyle(.secondary)
                        }
                    }
                    .padding(.bottom, BoardStyle.Space.m)
                } else {
                    ChatRowLayout(name: OmniSearch.owner(hit.botId, in: store) ?? "Chat", unread: 0,
                                  date: hit.createdAt.apiDate) {
                        EmptyView()
                    } subtitle: {
                        snippet(of: hit, words: words)
                    }
                    .padding(.vertical, BoardStyle.Space.m)
                }
            }
            .background(BoardStyle.paper)
            .contentShape(Rectangle())
        }
        .buttonStyle(HomePressStyle())
        .accessibilityIdentifier("search-message-\(hit.id)")
        .homeRow()
    }

    /// The words of a message around the match, two lines at most.
    private func snippet(of hit: OmniSearch.MessageHit, words: [String]) -> some View {
        Text(OmniSearch.highlighted((hit.role == "user" ? "You: " : "") + hit.snippet, words))
            .font(.subheadline).foregroundStyle(.secondary)
            .lineLimit(2)
            // The grid of the row gives a cell one line unless the text asks for its height.
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// A chat works while its row says so (AppStore.chatWorks), as in the sidebar of the Mac: it is in Working.
    private func works(_ item: ChatListItem, at date: Date) -> Bool { store.chatWorks(item, at: date) }

    /// What asks for the person comes first on Product: the rules that breach now, then the cards that wait. Each row
    /// draws nothing when there is nothing to show. The breaches of the business are not here: Support past SLA is a
    /// row of the list of Support, and the product issues past SLA and of high priority are the to-dos themselves.
    @ViewBuilder
    private var attention: some View {
        // The rules read the clock, so the card checks them again each minute.
        TimelineView(.periodic(from: .now, by: 60)) { timeline in
            let items = store.attentionItems(now: timeline.date).filter { $0.kind != .business }
            AttentionCard(items: items, open: open)
                .padding(.bottom, items.isEmpty ? 0 : BoardStyle.Space.m)
        }
        .homeRow(top: BoardStyle.Space.s)
        // Each card whole, as its chat shows it, in place of a count that opened them (the person, 2026-11-26: "1 card
        // waits for you → just render the whole card or cards inline there").
        ForEach(waitingCards) { waitingCard($0) }
    }

    /// The cards that wait, in the order of Cards (InboxPresentation.entries), and a card put off with Later at the end,
    /// as DecisionQueue puts it. A card stays while its answer waits for its Undo, as in its chat, and leaves once the
    /// answer is sent.
    private var waitingCards: [Decision] {
        let entries = InboxPresentation.entries(decisions: store.decisions)
        return entries.filter { $0.inboxDeferredAt == nil } + entries.filter { $0.inboxDeferredAt != nil }
    }

    /// A card that waits: the name of its chat, which opens the chat at the card, over the card with its options, its
    /// draft, its previews and its X (DecisionCard).
    private func waitingCard(_ card: Decision) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            Button { pushRoute?(store.decisionChatRoute(for: card)) } label: {
                HStack(spacing: BoardStyle.Space.xs) {
                    Text(OmniSearch.owner(store.conversationBotId(for: card), in: store) ?? store.botName(card.botId))
                        .lineLimit(1)
                    Image(systemName: "chevron.right").imageScale(.small)
                }
                .font(.footnote).foregroundStyle(.secondary)
                .frame(minHeight: 44, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(HomePressStyle())
            .accessibilityHint("Opens the chat of this card")
            .accessibilityIdentifier("home-card-chat-\(card.id)")
            DecisionCard(decision: card)
        }
        .padding(.bottom, BoardStyle.Space.m)
        .homeRow()
    }

    /// Archive, or Unarchive for a chat that is archived. An archived chat moves to Archived, the page that the last row
    /// of the list opens, and Unarchive takes it back to its section. It runs no routine and sends no notification until
    /// a message of the person brings it back (agent_chats.py).
    private func archiveButton(_ bot: Bot) -> some View {
        Button { Task { await store.archiveBot(bot, archived: !bot.archived) } } label: {
            Label(bot.archived ? "Unarchive" : "Archive", systemImage: bot.archived ? "tray.and.arrow.up" : "archivebox")
        }
        .tint(bot.archived ? BoardStyle.husk : .gray)
        .accessibilityIdentifier((bot.archived ? "unarchive-bot-" : "archive-bot-") + bot.id)
    }

    /// Mute or Unmute, beside Archive, as "Hide Alerts" in Messages and Mute in Telegram (BotChatMute).
    private func muteButton(_ bot: Bot) -> some View {
        Button { Task { await store.muteBot(bot, muted: bot.notifications) } } label: {
            Label(BotChatMute.label(bot), systemImage: BotChatMute.symbol(bot))
        }
        .tint(BoardStyle.husk)
        .accessibilityIdentifier("mute-bot-\(bot.id)")
    }

    /// Pin or Unpin, beside Mute on a swipe to the left and alone on a swipe to the right, as in Messages and
    /// Telegram. A pinned chat moves to Pinned at the top of the list and stays there while it is idle: the Mac does
    /// not archive it (AgentChats._may_archive).
    private func pinButton(_ bot: Bot) -> some View {
        Button { Task { await store.pinBot(bot, pinned: !bot.pinned) } } label: {
            Label(bot.pinned ? TeamChatPin.unpin : TeamChatPin.pin, systemImage: bot.pinned ? "pin.slash" : "pin")
        }
        .tint(BoardStyle.husk)
        .accessibilityIdentifier((bot.pinned ? "unpin-bot-" : "pin-bot-") + bot.id)
    }

    /// Pin or Unpin for a chat of a team: the same choice as its menu (TeamChatMuteMenu).
    private func teamPinButton(_ pin: TeamChatPin.ListAction) -> some View {
        Button {
            store.error = nil
            Task { await store.setTeamChatPinned(pin.room, chat: pin.chat, direct: pin.direct, pinned: pin.pinned) }
        } label: {
            Label(pin.label, systemImage: pin.symbol)
        }
        .tint(BoardStyle.husk)
        .disabled(TeamChatPin.waits(TeamChatPin.key(room: pin.room, chat: pin.chat, direct: pin.direct),
                                    store.teamChatPinChoices))
        .accessibilityIdentifier("chat-row-pin-swipe")
    }

    /// Mute or Unmute for a named chat of a team: the same choice as its menu (TeamChatMuteMenu).
    private func teamMuteButton(_ mute: TeamChatMute.ListAction) -> some View {
        Button {
            store.error = nil
            Task { await store.setTeamChatNotifications(mute.room, chat: mute.chat, enabled: mute.enabled) }
        } label: {
            Label(mute.label, systemImage: mute.symbol)
        }
        .tint(BoardStyle.husk)
        .disabled(TeamChatMute.waits(mute.chat, store.teamChatMuteChoices))
        .accessibilityIdentifier("chat-row-mute-swipe")
    }

    /// "team-chat-<room>" for a team, "team-chat-<room>-<chat>" for a named chat, "direct-chat-<member>" for a direct
    /// chat, "bot-direct-chat-<team bot ID>" for a direct chat with a bot.
    static func identifier(_ chat: TeamChatKey) -> String {
        if let bot = chat.bot { return "bot-direct-chat-" + bot }
        return chat.member.map { "direct-chat-" + $0 } ?? "team-chat-" + chat.room + (chat.chat.map { "-" + $0 } ?? "")
    }

}

/// A section of Chats, as a section of the sidebar of Slack: the chats that work, the chats that the person pinned,
/// the unread chats, the chats of one project, the chats with people, the agents of an earlier release, or Archived
/// (ChatList.sections, ChatList.tree). Chats on the iPhone shows them in one level: the title of each section over all
/// its chats (ChatSectionHeader), and Archived as one row that opens a page (ArchivedChatsRow). The Mac sidebar folds
/// them as Slack does (MacSidebar, ChatSections), and keeps the sections that the person opened: one section on each
/// line (open, toggle).
struct ChatListSection: Identifiable, Equatable {
    enum Kind: Equatable {
        /// The chats that work or whose card waits for the person (AppStore.chatWorks), at the top of Chats on the
        /// iPhone (ChatList.tree; the person, 2026-12-01: "Working can not be a filter remove that button from there
        /// and just make it a section at top"). A chat is here while it works, and not in its other section.
        case working
        /// The chats that the person pinned, as the Starred section of Slack: the pinned agent chats and the pinned
        /// chats of the teams. The person chose these chats to have them at hand. Its name is Pinned, not Starred as
        /// in Slack (the person, 2026-12-01: "Change starred to pinned").
        case pinned
        /// The chats with an unread message that the person did not pin, under Pinned in Chats on the iPhone
        /// (ChatList.unreadSection): the person asked for the unread chats at the top.
        case unread
        /// The chats of a project, its own chat first: the ID of the project.
        case project(String)
        /// The teams, their named chats, and the direct chats with a person or with a bot of a team.
        case people
        /// The agents of an earlier release, which are no project, with their chats, and the chats whose project is
        /// gone (AgentChats.orphans).
        case others
        /// The archived chats and agents, newest activity first. Chats has them on their own page behind the last row
        /// (ArchivedChatsRow), and the Mac sidebar in its folded Archived (ChatSections.archived).
        case archived
    }

    let kind: Kind
    let title: String
    let items: [ChatListItem]

    /// The ID of Working (ChatListSection.Kind.working).
    static let workingId = "working"

    var id: String {
        switch kind {
        case .working: Self.workingId
        case .pinned: "pinned"
        case .unread: "unread"
        case .project(let id): "project-" + id
        case .people: "people"
        case .others: "others"
        case .archived: "archived"
        }
    }

    /// The rows of a section that keeps its active chats in sight: every chat when `all`, else the chats that `stays`
    /// keeps. A folded section of the Mac sidebar keeps them (MacSidebar.stays).
    func shown(all: Bool, stays: (ChatListItem) -> Bool) -> [ChatListItem] {
        all ? items : items.filter(stays)
    }

    /// The name of the row of a chat. The title of a project's section names the project, so its own chat shows the
    /// name and a further chat its title. Elsewhere a chat names its agent too (Bot.listName).
    func title(of bot: Bot) -> String {
        if case .project = kind { return bot.isChat ? bot.chatLabel : bot.name }
        return bot.listName
    }

    /// The sections of the Mac sidebar that the person opened, from the kept value.
    static func open(_ kept: String) -> Set<String> {
        Set(kept.split(separator: "\n").map(String.init))
    }

    /// The kept value with the section `id` opened or folded.
    static func toggle(_ id: String, _ kept: String) -> String {
        var lines = kept.split(separator: "\n").map(String.init).filter { $0 != id }
        if !open(kept).contains(id) { lines.append(id) }
        return lines.joined(separator: "\n")
    }
}

/// The title of a section of Chats over its chats, as a section of the sidebar of Slack (the person, 2026-12-01:
/// "let's remove the folders it adds too much hiding. On telegram and others one level seems to work fine."). Nothing
/// folds, so it has no chevron, and it shows no symbol and no number (the person, 2026-11-26: "Don't need counts of
/// chats stressful"): the quiet title of a group of the search of Chats (searchHeader). The first one starts close
/// under the bar.
struct ChatSectionHeader: View {
    let title: String
    /// The ID of the section (ChatListSection.id).
    let id: String
    var first = false

    var body: some View {
        Text(title)
            .font(.subheadline.weight(.semibold))
            .foregroundStyle(.secondary)
            .lineLimit(1)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.top, first ? BoardStyle.Space.s : BoardStyle.Space.l)
            .padding(.bottom, BoardStyle.Space.xs)
            .background(BoardStyle.paper)
            .accessibilityAddTraits(.isHeader)
            .accessibilityIdentifier("chat-section-" + id)
    }
}

/// The last row of Chats, under Personal: the archived chats, on a page of their own that a tap opens (the person:
/// "Archived should be behind a tap just one row with number at bottom of chats"), as Archived Chats of Telegram. The
/// row names no number (the person, 2026-11-26: "Don't need counts of chats stressful"). Its gray chevron leads to a
/// page, as in a list of settings.
struct ArchivedChatsRow: View {
    @ScaledMetric(relativeTo: .title3) private var symbolWidth: CGFloat = 28
    let title: String
    let tap: () -> Void

    var body: some View {
        Button(action: tap) {
            HStack(spacing: BoardStyle.Space.m) {
                // The box of Archive in Mail.
                Image(systemName: "archivebox")
                    .font(.title3)
                    .foregroundStyle(BoardStyle.control)
                    .frame(width: symbolWidth)
                    .accessibilityHidden(true)
                Text(title)
                    .font(.body)
                    .foregroundStyle(.primary)
                    .lineLimit(1)
                Spacer(minLength: 0)
                Image(systemName: "chevron.right")
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(.tertiary)
                    .accessibilityHidden(true)
            }
            .frame(minHeight: 44)
            .padding(.vertical, BoardStyle.Space.m)
            .background(BoardStyle.paper)
            .contentShape(Rectangle())
        }
        .buttonStyle(HomePressStyle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(title)
        .accessibilityAddTraits(.isButton)
        .accessibilityIdentifier("chats-archived")
    }
}

/// A Send that starts a chat leaves the chat closed (sendNewChat): the Send of the message box, and Send to a new agent
/// in a chat, which keeps the person in that chat. The new chat works, so it is in Working at the top of Chats, and the
/// list scrolls to it. The Live Activity of several working agents opens Chats at Working too (showWorkingChats).
private struct NewChatReveal: ViewModifier {
    @Environment(AppStore.self) private var store

    func body(content: Content) -> some View {
        ScrollViewReader { proxy in
            content
                .onReceive(NotificationCenter.default.publisher(for: .showWorkingChats)) { _ in
                    withAnimation { proxy.scrollTo(ChatListSection.workingId, anchor: .top) }
                }
                .onChange(of: store.newChatSend) { _, send in
                    guard let send, let bot = store.bots.first(where: { $0.id == send.chat }) else { return }
                    let item = ChatListItem.bot(bot).id
                    let store = store
                    Task {
                        // The chat is in the list after the update that its message makes.
                        try? await Task.sleep(for: .milliseconds(150))
                        let sections = ChatList.sections(bots: store.bots, latest: store.chatSummaries.newestActivity,
                                                          rooms: store.shownTeamRooms, local: store.newestLocalMessages)
                        // Every section but Archived shows its chats.
                        guard sections.contains(where: { $0.kind != .archived && $0.items.contains { $0.id == item } })
                        else { return }
                        withAnimation { proxy.scrollTo(item) }
                    }
                }
        }
    }
}

extension Notification.Name {
    /// A link to the agents that work (HomeScreenLink.working) asks Chats to show Working, its first section.
    static let showWorkingChats = Notification.Name("coconut.showWorkingChats")
}

extension View {
    /// A row of the Chats list: the paper behind it, no line under it, and the side space of the page.
    func homeRow(inset: CGFloat = BoardStyle.Space.l, top: CGFloat = 0) -> some View {
        listRowInsets(EdgeInsets(top: top, leading: inset, bottom: 0, trailing: inset))
            .listRowSeparator(.hidden)
            .listRowBackground(BoardStyle.paper)
    }
}

struct HomePressStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.opacity(configuration.isPressed ? 0.55 : 1)
    }
}

/// The pull requests on Product: the open pull requests of the engineering report, which the dashboards repository
/// publishes. Product is their one tab. They add nothing to the badge of the tab, which counts the to-dos of Product
/// (TodoCounts): a pull request is the state of the product, not a to-do. The issues of the product are its to-dos.
enum ProductWork {
    /// The reports that Product reads.
    static let reports = ["engineering"]

    struct Change: Equatable {
        let additions: String
        let deletions: String
    }

    /// One row: an issue or a pull request.
    struct Item: Identifiable, Equatable {
        let id: String
        let title: String
        /// The number, the state, the person and the day, in one line.
        let detail: String
        let symbol: String
        let tint: Color
        let url: URL?
        /// The lines that a pull request adds and removes.
        var change: Change? = nil
    }

    /// The open pull requests of every repository of the report, newest change first. The symbol is the state of the
    /// checks. A row names its repository when more than one repository has a pull request open.
    static func pulls(_ data: BusinessValue?, now: Date = .now) -> [Item] {
        guard let data else { return [] }
        let repositories = data["data"].object.filter { !$0.value["pullRequests"]["nodes"].array.isEmpty }
        let named = repositories.count > 1
        let pulls = repositories.flatMap { key, repository in
            repository["pullRequests"]["nodes"].array.map { (key: key, name: repository["name"].text.isEmpty ? key : repository["name"].text, pull: $0) }
        }
        return pulls.sorted { ($0.pull["updatedAt"].text, $0.pull["url"].text) > ($1.pull["updatedAt"].text, $1.pull["url"].text) }
            .map { key, name, node in
                let pull = PullRequestRow(node)
                let number = node["number"].number.map { "#\(Int($0))" }
                let author = node["author"]["login"].text
                let day = node["updatedAt"].text.apiDate.map { BusinessFormat.date($0, now: now) }
                let detail = [named ? [name, number].compactMap { $0 }.joined(separator: " ") : number,
                              author.isEmpty ? nil : author, pull.state, day].compactMap { $0 }.joined(separator: " · ")
                let tint: Color = switch pull.checks {
                case "SUCCESS": BoardStyle.positive
                case "FAILURE", "ERROR": BoardStyle.attention
                default: .secondary
                }
                return Item(id: "pull-" + key + "-" + (number ?? node["url"].text), title: pull.title, detail: detail,
                            symbol: pull.checkSymbol, tint: tint, url: pull.url,
                            change: Change(additions: pull.additions, deletions: pull.deletions))
            }
    }
}

func latestConversationMessage(in messages: [Message]) -> Message? {
    let textMessages = messages.filter(isPreviewText)
    let content = textMessages.filter { !isCompletionLabel($0) }
    return (content.isEmpty ? textMessages : content).max {
        ($0.createdAt.apiDate ?? .distantPast) < ($1.createdAt.apiDate ?? .distantPast)
    }
}

/// The second line of a home row. A pending card comes first, because the face already shows work.
enum BotRowSubtitle: Equatable {
    case needsYou
    case phase(BotPhase)
    case health(BotHealth)
    case preview

    init(needsYou: Bool, phase: BotPhase?, health: BotHealth? = nil) {
        if needsYou { self = .needsYou } else if let phase { self = .phase(phase) } else if let health { self = .health(health) } else { self = .preview }
    }

    /// VoiceOver reads what the row shows: its name (`name`, the title of a further chat in its project's section), and
    /// the unread count only when there is one.
    func accessibilityLabel(bot: Bot, name: String? = nil, preview: String, queued: Int = 0) -> String {
        var parts = [name ?? bot.name]
        switch self {
        case .needsYou: parts.append(StatusLabel.label(for: "needs_you"))
        case .phase(let phase): parts += [phase.label] + [MessageQueue.label(queued)].compactMap { $0 }
        case .health(let health): parts.append(health.label)
        case .preview: parts += [bot.status.replacingOccurrences(of: "_", with: " "), preview]
        }
        if !bot.notifications { parts.append(TeamChatMute.spoken) }
        if BotChatMute.unread(bot) > 0 { parts.append(UnreadBadge.spoken(bot.unreadCount)) }
        return parts.joined(separator: ", ")
    }
}

struct BotContactRow: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let bot: Bot
    /// The name of the row. A further chat of a project shows its title next to the name of the project.
    var title: String? = nil
    /// The pin mark of a pinned chat where no Pinned row names it: in Working and in search.
    var pinned = false
    /// The row reads the summary of its bot, not the messages, so a streamed word does not redraw it.
    private var summary: BotChatSummary { store.chatSummaries[bot.id] }
    /// The line under the name: never empty.
    private var preview: String { Self.preview(of: bot, in: store) }

    /// The newest message of a chat in one line, with "You: " or the name of another project that wrote it. A card of
    /// the grid of the working agents (ChatGridLabel) shows it too, once its agent stops.
    static func preview(of bot: Bot, in store: AppStore) -> String {
        let summary = store.chatSummaries[bot.id]
        guard let message = summary.latestMessage else {
            return ChatRowText.line(TranscriptPresentation.previewText(
                TranscriptPresentation.previewFallback(bot.lastMessage, streaming: summary.streaming)))
        }
        let sender = message.senderBotId.flatMap { id in id == bot.id ? nil : store.bots.first { $0.id == id }?.name ?? "Deleted project" }
        let prefix = message.role == "user" ? "You: " : sender.map { $0 + ": " } ?? ""
        let body = AttachmentOnly.isMarker(message.text) ? "Photo" : TranscriptPresentation.previewText(message.text)
        return ChatRowText.line(prefix + (message.photo?.preview ?? body))
    }
    private var lastMessageDate: Date? { summary.newestDate }
    private var phase: BotPhase? { store.botPhase(bot) }

    var body: some View {
        let subtitle = BotRowSubtitle(needsYou: store.botNeedsYou(bot), phase: phase, health: bot.health)
        // A working chat dates its row by its last action, which the line under the name names, not by its newest
        // message: a web search that began 23 seconds ago shows 23s, as the working line of the chat does.
        let step: Date? = if case .phase = subtitle { store.botStepStart(bot) } else { nil }
        // A project has no face: its name and its state are the row.
        ChatRowLayout(name: title ?? bot.name, unread: BotChatMute.unread(bot), date: lastMessageDate, step: step,
                      muted: !bot.notifications, pinned: pinned) {
            EmptyView()
        } subtitle: {
            Group {
                // A pending card or a working phase takes the place of the last message, like a typing notice.
                switch subtitle {
                case .needsYou:
                    StatusLabel(status: "needs_you", compact: true)
                        .transition(.opacity)
                        .accessibilityIdentifier("bot-needs-you-\(bot.id)")
                case .phase(let phase):
                    HStack(spacing: BoardStyle.Space.xs) {
                        ShimmerText(text: phase.label)
                        // The messages of the person that wait for the next turn.
                        if let queued = MessageQueue.label(store.queuedCount(bot.id)) {
                            Text("· " + queued).foregroundStyle(.secondary).lineLimit(1)
                                .accessibilityIdentifier("bot-queued-\(bot.id)")
                        }
                    }
                    .font(.subheadline)
                    .transition(.opacity)
                case .health(let health):
                    Text(health.label)
                        .font(.subheadline).foregroundStyle(BoardStyle.attention)
                        .lineLimit(1)
                        .transition(.opacity)
                        .accessibilityIdentifier("bot-health-\(bot.id)")
                case .preview:
                    Text(preview)
                        .font(.subheadline).foregroundStyle(.secondary)
                        .lineLimit(dynamicTypeSize.isAccessibilitySize ? 2 : 1)
                        .transition(.opacity)
                }
            }
            .animation(BoardStyle.fade(reduceMotion: reduceMotion), value: subtitle)
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(subtitle.accessibilityLabel(bot: bot, name: title,
                                                        preview: subtitle == .preview ? preview : "",
                                                        queued: store.queuedCount(bot.id)))
    }
}

enum ChatRowText {
    /// The line under the name. A chat without a message says so, for a bot as for a team, so no row has an empty line.
    static func line(_ preview: String) -> String {
        preview.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? TeamChatPreview.empty : preview
    }
}

/// The layout of one row of the Chats list and of the Mac sidebar, for a bot and a team, as the chat list of WhatsApp.
/// The face comes first. A grid of two lines follows. The name and the age of the newest message share the first line.
/// A working chat shows the time of its newest step there instead, to the second and live (`step`).
/// The line under the name and the badges share the second line. The badges are the mark of a muted chat
/// (`bell.slash`), the round "@" mark of a team whose unread message names this person, and then the unread count. WhatsApp and Telegram have the same mark. The age
/// and the badges end at one right edge. No line is empty, so a row of one line has its text centered on the face.
/// At the accessibility text sizes the name, the age with the badges, and the line under the name each have their
/// own line.
struct ChatRowLayout<Face: View, Subtitle: View>: View {
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    let name: String
    let unread: Int
    let date: Date?
    /// The start of the step that a working chat does now, which the line under the name names. The row then shows the
    /// time since it started (23s, 4m 5s), as the working line of the chat does.
    var step: Date? = nil
    var mentioned = false
    /// The person muted the chat (TeamChatMute).
    var muted = false
    /// The chat is pinned and shows at the top of the list (TeamChatPin).
    var pinned = false
    @ViewBuilder let face: () -> Face
    @ViewBuilder let subtitle: () -> Subtitle

    var body: some View {
        HStack(spacing: BoardStyle.Space.m) {
            face()
            if dynamicTypeSize.isAccessibilitySize {
                // The badge grows with the text and stands on its own line, so it covers no name.
                VStack(alignment: .leading, spacing: BoardStyle.Space.line) {
                    nameText
                    if hasAge || hasBadges {
                        HStack(spacing: BoardStyle.Space.s) {
                            if hasAge { ageText }
                            badges
                        }
                    }
                    subtitle()
                }
            } else {
                // The name and the age share the first baseline. The badges fill the second line: a badge is as high
                // as the line under the name. The gap between the columns keeps the text clear of the wider of the
                // age and the badges.
                Grid(alignment: .leadingFirstTextBaseline, horizontalSpacing: BoardStyle.Space.l,
                     verticalSpacing: BoardStyle.Space.line) {
                    GridRow {
                        nameText.frame(maxWidth: .infinity, alignment: .leading)
                        if hasAge {
                            ageText.fixedSize().gridColumnAlignment(.trailing)
                        }
                    }
                    GridRow(alignment: .center) {
                        subtitle()
                        if hasBadges {
                            // The row centers its cells. A frame of no height adds no height to the line. A badge thus
                            // does not move the text and does not make the row taller.
                            badges.fixedSize().frame(height: 0).gridColumnAlignment(.trailing)
                        }
                    }
                }
            }
        }
        .frame(minHeight: 52)
    }

    private var hasBadges: Bool { unread > 0 || mentioned || muted || pinned }
    private var hasAge: Bool { step != nil || date != nil }

    private var nameText: some View {
        Text(name).font(.body.weight(unread > 0 ? .semibold : .regular)).lineLimit(1)
    }

    private var ageText: some View {
        Group {
            if let step {
                StepTimeLabel(start: step)
            } else if let date {
                CompactAgeLabel(date: date)
            }
        }
        .font(.footnote.monospacedDigit()).foregroundStyle(.secondary)
    }

    /// The mark of a muted chat, the "@" mark, then the unread count.
    private var badges: some View {
        HStack(spacing: BoardStyle.Space.xs) {
            if muted { MutedMark() }
            if pinned { MutedMark(symbol: "pin") }
            if mentioned { MentionBadge() }
            if unread > 0 { UnreadBadge(count: unread) }
        }
    }
}

/// The mark of a muted chat in the secondary color, as WhatsApp has it: in the font of the line under the name, so it
/// is as high as that line. The label of the row says it to VoiceOver (TeamRowSpeech), so the mark itself is silent.
struct MutedMark: View {
    /// The mark of a pinned chat at the top of the list uses the same form with the line symbol `pin`.
    var symbol = TeamChatMute.mark

    var body: some View {
        Image(systemName: symbol)
            .font(.subheadline)
            .foregroundStyle(.secondary)
            .accessibilityHidden(true)
    }
}

/// The mark of a team whose unread message names this person: an "@" in a circle of the size and the fill of the
/// unread badge. The label of the row says it to VoiceOver (TeamRowSpeech), so the mark itself is silent.
struct MentionBadge: View {
    @ScaledMetric(relativeTo: .subheadline) private var size = BoardStyle.badge

    var body: some View {
        Text("@")
            .font(.caption2.weight(.semibold))
            .foregroundStyle(BoardStyle.controlLabel)
            .frame(width: size, height: size)
            .background(UnreadBadge.fill, in: Circle())
            .accessibilityHidden(true)
    }
}

/// The unread count of a chat: a filled round badge in the green of the New line of a chat, with digits in the paper
/// color. One digit gives a circle, more digits a capsule of the same height, and over 99 shows "99+".
struct UnreadBadge: View {
    let count: Int
    @ScaledMetric(relativeTo: .subheadline) private var size = BoardStyle.badge

    var body: some View {
        let text = Self.text(count)
        Text(text)
            .font(.caption2.weight(.semibold).monospacedDigit())
            .foregroundStyle(BoardStyle.controlLabel)
            .lineLimit(1)
            .fixedSize()
            .padding(.horizontal, Self.sidePadding(text))
            .frame(minWidth: size, minHeight: size)
            // A plain color: a Mac sidebar draws `Color.primary` with the vibrancy of its material, which would make
            // the fill of the badge pale.
            .background(Self.fill, in: Capsule())
            .accessibilityElement()
            .accessibilityLabel(Self.spoken(count))
            .accessibilityIdentifier("unread-badge")
    }

    /// The green of the New line of a chat (BoardStyle.green), never black. Unread is green everywhere.
    static let fill = BoardStyle.green

    /// The digits of the badge. Over 99 shows "99+".
    nonisolated static func text(_ count: Int) -> String { count > 99 ? "99+" : "\(count)" }

    /// The space at each side of the digits. One character has none, so the badge is a circle of its height. More
    /// characters give a capsule.
    nonisolated static func sidePadding(_ text: String) -> CGFloat { text.count > 1 ? BoardStyle.Space.s : 0 }

    /// What VoiceOver says for the count of a row, a tile and the badge.
    nonisolated static func spoken(_ count: Int) -> String { count == 1 ? "1 unread message" : "\(count) unread messages" }
}

struct BotActivityDot: View {
    @Environment(AppStore.self) private var store
    @ScaledMetric(relativeTo: .footnote) private var size = 10
    let bot: Bot
    var body: some View {
        if store.isBotActive(bot) {
            Circle().fill(BoardStyle.positive).frame(width: size, height: size)
                .overlay(Circle().stroke(BoardStyle.paper, lineWidth: 2))
                .offset(x: 2, y: 2)
                .accessibilityElement().accessibilityLabel("Working")
                .accessibilityIdentifier("bot-active-\(bot.id)")
        }
    }
}
