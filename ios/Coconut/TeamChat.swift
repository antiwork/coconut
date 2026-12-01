import Foundation

// The Team chat of the app (docs/team-log.md, "Team chat"). The values come from the Mac, and in the end from the
// other members of the team. So a decode keeps each field that can be missing optional, and a page drops a message
// that it cannot read instead of the whole page.

/// The key of one chat of a team: the Team chat of a room, a named chat of the room (docs/team-log.md, "Chats of a
/// team"), the direct chat of this person with one other member of the room ("Direct messages"), or the direct chat
/// of this person with one bot of the team ("Direct chat with an agent"). The view, the route, the store and the paths
/// of the requests use it, so each chat has one code path. A room ID alone names the Team chat of the room.
struct TeamChatKey: Hashable, Sendable, ExpressibleByStringLiteral {
    let room: String
    /// The member ID of the other person of a direct chat. Nil for each other chat.
    var member: String? = nil
    /// The ID of a named chat. Nil for each other chat.
    var chat: String? = nil
    /// The team bot ID (`t-<room>-<entry>`) of a direct chat with a bot. Nil for each other chat.
    var bot: String? = nil
    /// The thread of a named chat that this key shows on its own: one notice of an inbox chat (docs/team-log.md, "Inbox
    /// chats"), with the answers to it. Nil for the whole chat.
    var thread: String? = nil

    init(room: String, member: String? = nil, chat: String? = nil, bot: String? = nil, thread: String? = nil) {
        self.room = room
        self.member = member
        self.chat = chat
        self.bot = bot
        self.thread = chat == nil ? nil : thread
    }

    init(stringLiteral room: String) { self.init(room: room) }

    /// A direct chat: with a person or with a bot.
    var isDirect: Bool { member != nil || bot != nil }

    /// The whole chat of a key of one thread: the inbox that lists the thread.
    var wholeChat: TeamChatKey { TeamChatKey(room: room, member: member, chat: chat, bot: bot) }

    /// The key of one thread of this chat.
    func inThread(_ thread: String) -> TeamChatKey { TeamChatKey(room: room, chat: chat, thread: thread) }

    /// The path of the chat on the Mac. The messages and the read position are under it. A direct chat with a bot has
    /// the path of a direct chat with the team bot ID in the place of the member ID. A named chat has the path of the
    /// Team chat, and each request names the chat (`query`, and `chat` in a body).
    var path: String {
        guard let other = member ?? bot else { return "team/rooms/\(room)" }
        return "team/rooms/\(room)/directs/\(other)"
    }

    /// The entry ID of the `bot` entry of a direct chat with a bot: the last part of the team bot ID. The thread of a
    /// notification of the chat has it.
    var botEntry: String? { bot.flatMap { $0.split(separator: "-").last.map(String.init) } }

    /// The part of a query that names a named chat ("&chat=<ID>") and one of its threads ("&thread=<ID>"), or nothing
    /// for another chat.
    var query: String { (chat.map { "&chat=" + $0 } ?? "") + (thread.map { "&thread=" + $0 } ?? "") }
}

/// One named chat of a room, from `chats` of the list of the teams: its ID, its name, and the fields that the room has
/// for the Team chat. An older service sends no `chats`.
struct TeamNamedChat: Decodable, Identifiable, Equatable, Sendable {
    var id: String
    var name: String
    var createdAt: String? = nil
    /// True when this person made the chat, so this person can rename and delete it (TeamChatManagement). An older
    /// service sends none.
    var mine: Bool? = nil
    var unread: Int? = nil
    var lastMessage: TeamLastMessage? = nil
    var mentioned: Bool? = nil
    var mentionFirst: Int? = nil
    var typing: TeamTypingList? = nil
    /// False when this person muted the chat on this Mac (TeamChatMute). A Mac for a team only and an older service
    /// send none, and the row then has no action "Mute".
    var notifications: Bool? = nil
    /// True when this person pinned the chat on this Mac (TeamChatPin). A Mac for a team only and an older service send
    /// none.
    var pinned: Bool? = nil
    /// True for an inbox chat (docs/team-log.md, "Inbox chats"): agents deliver their alerts and reports there, so it
    /// opens as a list of notices, and `unread` counts the unread notices. An older service sends none.
    var inbox: Bool? = nil
}

extension TeamRoom {
    /// The named chats of the room in the order of the Mac. An older service sends none.
    var namedChats: [TeamNamedChat] { chats ?? [] }

    /// The room as one of its chats shows it: for a named chat, a copy whose fields of the Team chat (the unread count,
    /// the newest message, the mention, who types and the time) are those of the named chat, and whose `shownChat` is
    /// that chat. So the row, the title and the chat view of the Team chat show a named chat with no code of their
    /// own. Nil for a chat that the room no longer has. Nil as the ID gives the room as it is: the Team chat.
    func inChat(_ id: String?) -> TeamRoom? {
        guard let id else { return self }
        guard let chat = namedChats.first(where: { $0.id == id }) else { return nil }
        var room = self
        room.shownChat = chat
        room.unread = chat.unread
        room.lastMessage = chat.lastMessage
        room.mentioned = chat.mentioned
        room.mentionFirst = chat.mentionFirst
        room.typing = chat.typing
        room.createdAt = chat.createdAt
        return room
    }

    /// The rooms of the named chats of this room (inChat), in the order of the Mac.
    var namedChatRooms: [TeamRoom] { namedChats.compactMap { inChat($0.id) } }

    /// The key of the chat that this room shows: the Team chat, or its named chat.
    var chatKey: TeamChatKey { TeamChatKey(room: room, chat: shownChat?.id) }

    /// The title of the chat that this room shows: the name of the named chat, else the name of the team.
    var title: String { shownChat?.name ?? name }

    /// The name of the chat and the name of the team, as the subtitle of a banner and an alert of a message have it:
    /// "Design · Example Team" for a named chat, the name of the team for the Team chat.
    var chatAndTeam: String { shownChat.map { $0.name + " · " + name } ?? name }

    /// A new message of the chat that this room shows notifies this person: the switch of the team is on, and the
    /// person did not mute the named chat. A mention notifies also without this (MessageBanners).
    var chatNotifies: Bool { notifiesPhone && shownChat?.notifications != false }

    /// The person muted the named chat that this room shows. The row of the chat then has the mark (TeamChatMute).
    var shownChatMuted: Bool { shownChat?.notifications == false }

    /// The choice to pin the chat that this room shows: of the named chat, else of the Team chat. Nil for a Mac for a
    /// team only and an older service.
    var chatPinChoice: Bool? { shownChat.map(\.pinned) ?? pinned }

    /// The person pinned the chat that this room shows (TeamChatPin).
    var chatPinned: Bool { chatPinChoice == true }

    /// The chat that this room shows is an inbox chat: it opens as a list of notices (TeamInboxView).
    var isInbox: Bool { shownChat?.inbox == true }
}

extension TeamRooms {
    /// True while the list has the chat: its team, and for a named chat that chat. A direct chat stays while its team
    /// stays, also after the other member left. This is the one rule of a chat that goes: the store drops it, the
    /// iPhone closes its view, and the Mac sidebar selects the Inbox.
    func has(_ chat: TeamChatKey) -> Bool {
        rooms.contains { $0.room == chat.room && $0.inChat(chat.chat) != nil }
    }
}

/// The choice of this person to mute one named chat (docs/team-log.md, "Notifications"). A plain message of a muted
/// chat notifies nothing. A message that names this person still notifies, and the unread count does not change. Each
/// member has the action, not only the admin. The Team chat has no action: the switch "Notifications" of the team is
/// for it and for each chat.
enum TeamChatMute {
    static let mute = "Mute"
    static let unmute = "Unmute"
    /// The mark at the end of the row of a muted chat.
    static let mark = "bell.slash"

    /// The label of the action on the row of `chat`, or nil when the row has no action: a team that is not active, a
    /// Mac for a team only, or an older service.
    static func action(_ chat: TeamNamedChat, in room: TeamRoom) -> String? {
        guard room.status == .active, let enabled = chat.notifications else { return nil }
        return enabled ? mute : unmute
    }

    /// The symbol of the action in a menu.
    static func symbol(_ chat: TeamNamedChat) -> String { chat.notifications == false ? "bell" : mark }

    /// True when the row of `chat` shows the mark.
    static func showsMark(_ chat: TeamNamedChat) -> Bool { chat.notifications == false }

    /// What VoiceOver says for the mark.
    static let spoken = "Muted"

    /// True while a request to mute or unmute `chat` runs. Its action then waits, as the switch of the team waits.
    static func waits(_ chat: String, _ choices: [String: Bool]) -> Bool { choices[chat] != nil }

    /// The item "Mute" or "Unmute" of the menu of a row in the Chats list and the Mac sidebar.
    struct ListAction: Equatable {
        let room: String
        let chat: String
        let label: String
        let symbol: String
        /// The value that the request sends: true unmutes.
        let enabled: Bool
    }

    /// The item of the menu of a row of the Chats list, or nil. Only a row of a named chat has it, by the rule of the
    /// Team screen (`action`). The Team chat, a direct chat and an agent have none.
    static func listAction(_ item: ChatListItem) -> ListAction? {
        guard case .team(let room) = item, let chat = room.shownChat, let label = action(chat, in: room) else {
            return nil
        }
        return ListAction(room: room.room, chat: chat.id, label: label, symbol: symbol(chat),
                          enabled: chat.notifications == false)
    }

    /// The room as the Team screen shows it while requests run: each chat in `choices` has the new choice of the
    /// person (`notifications`) at once. When a request ends, its choice goes, and the room of the Mac shows again:
    /// the new state after a success, the old state after a failure.
    static func applying(_ choices: [String: Bool], to room: TeamRoom) -> TeamRoom {
        guard !choices.isEmpty, var chats = room.chats else { return room }
        for index in chats.indices {
            if let choice = choices[chats[index].id], chats[index].notifications != nil {
                chats[index].notifications = choice
            }
        }
        var shown = room
        shown.chats = chats
        return shown
    }
}

/// The choice of this person to mute a chat with an agent, as a channel of Slack and a named chat of a team
/// (TeamChatMute). A muted chat sends no notification, its unread messages count nowhere, and its row shows the mark.
/// A card of the chat still notifies, as a mention does in a muted team chat. The Mac keeps the choice as the
/// `notifications` of the chat, so every device of the person has it. A new chat of a muted project starts muted.
enum BotChatMute {
    static func label(_ bot: Bot) -> String { bot.notifications ? TeamChatMute.mute : TeamChatMute.unmute }

    /// The symbol of the action in a menu and a swipe.
    static func symbol(_ bot: Bot) -> String { bot.notifications ? TeamChatMute.mark : "bell" }

    /// The unread messages that count: none for a muted chat, so it never moves to "Unread" or the badge.
    static func unread(_ bot: Bot) -> Int { bot.notifications ? bot.unreadCount : 0 }
}

/// The choice of this person to pin a chat of a team: the Team chat, a named chat, or a direct chat
/// (docs/team-log.md, "Pinned chats"). The words and the symbols are those of a pinned agent.
enum TeamChatPin {
    static let pin = "Pin"
    static let unpin = "Unpin"

    /// The item "Pin" or "Unpin" of the menu of a row in the Chats list and the Mac sidebar.
    struct ListAction: Equatable {
        let room: String
        /// The named chat, or nil for the Team chat.
        let chat: String?
        /// The direct chat: the member ID of a person, or the team bot ID. Nil for a chat of the team.
        var direct: String? = nil
        let label: String
        let symbol: String
        /// The value that the request sends: true pins.
        let pinned: Bool
    }

    /// The item of the menu of the row of a chat of a team, or nil. "Unpin" shows in each state of the team, so a
    /// pinned chat of a team that this Mac left can leave the top of the list without a removal of its history.
    /// "Pin" shows only for an active team. A chat of a service that knows no pin of a direct chat has none.
    static func listAction(_ item: ChatListItem) -> ListAction? {
        switch item {
        case .team(let room):
            guard let choice = room.chatPinChoice, choice || room.status == .active else { return nil }
            return ListAction(room: room.room, chat: room.shownChat?.id, label: choice ? unpin : pin,
                              symbol: choice ? "pin.slash" : "pin", pinned: !choice)
        case .direct(let room, let direct):
            return directAction(room: room, chat: direct.member, pinned: direct.pinned)
        case .botDirect(let room, let direct):
            return directAction(room: room, chat: direct.bot, pinned: direct.pinned)
        case .bot:
            return nil
        }
    }

    /// The item of a direct chat, as a chat of a team. `pinned` is nil from a service that knows no pin of a direct
    /// chat, and the row then has no item.
    private static func directAction(room: TeamRoom, chat: String, pinned: Bool?) -> ListAction? {
        guard let pinned, pinned || room.status == .active else { return nil }
        return ListAction(room: room.room, chat: nil, direct: chat, label: pinned ? unpin : pin,
                          symbol: pinned ? "pin.slash" : "pin", pinned: !pinned)
    }

    /// The key of a chat in the choices that wait: the ID of the named chat, else the ID of the room, or for a
    /// direct chat the member ID of a person or the team bot ID.
    static func key(room: String, chat: String?, direct: String? = nil) -> String { direct ?? chat ?? room }

    /// True while a request to pin or unpin the chat runs. Its item then waits.
    static func waits(_ key: String, _ choices: [String: Bool]) -> Bool { choices[key] != nil }

    /// What VoiceOver says for a pinned chat.
    static let spoken = "Pinned"
}

/// The choices of the person that wait for the Mac, applied to the list of the teams: each chat shows its new mute
/// (TeamChatMute) and its new pin (TeamChatPin) at once. This is the one rule for the Chats list, the Mac sidebar and
/// the Team screen. When a request ends, its choice goes, and the list of the Mac shows again: the new state after a
/// success, the old state after a failure.
enum TeamChatChoices {
    static func applying(mutes: [String: Bool], pins: [String: Bool], to rooms: [TeamRoom]) -> [TeamRoom] {
        guard !mutes.isEmpty || !pins.isEmpty else { return rooms }
        return rooms.map { room in
            var shown = TeamChatMute.applying(mutes, to: room)
            if let pin = pins[TeamChatPin.key(room: room.room, chat: nil)], shown.pinned != nil { shown.pinned = pin }
            if var chats = shown.chats {
                for index in chats.indices {
                    if let pin = pins[chats[index].id], chats[index].pinned != nil { chats[index].pinned = pin }
                }
                shown.chats = chats
            }
            // The direct chats, a chat with a person and a chat with a bot, by the ID of the chat in the choices.
            if var directs = shown.directs {
                for index in directs.indices {
                    if let pin = pins[directs[index].member], directs[index].pinned != nil {
                        directs[index].pinned = pin
                    }
                }
                shown.directs = directs
            }
            if var directs = shown.botDirects {
                for index in directs.indices {
                    if let pin = pins[directs[index].bot], directs[index].pinned != nil { directs[index].pinned = pin }
                }
                shown.botDirects = directs
            }
            return shown
        }
    }
}

/// The items of the menu of the row of a chat of a team in the Chats list and the Mac sidebar, in their order: "Pin"
/// or "Unpin" first, as on the row of an agent, then "Mute" or "Unmute" for a named chat.
enum TeamChatMenuItem: Equatable {
    case pin(TeamChatPin.ListAction)
    case mute(TeamChatMute.ListAction)

    static func items(_ item: ChatListItem) -> [TeamChatMenuItem] {
        [TeamChatPin.listAction(item).map(TeamChatMenuItem.pin),
         TeamChatMute.listAction(item).map(TeamChatMenuItem.mute)].compactMap { $0 }
    }
}

/// Who makes, renames and deletes the named chats of a team. Each member of an active team makes a chat, as the service
/// says in `can_make_chats`, and only the member who made a chat renames and deletes it (`mine`). An older service sends
/// neither, and there only the admin does all three, as its `can_manage_chats` says.
enum TeamChatManagement {
    static let deleteTitle = "Delete this chat for everyone?"
    static let deleteMessage = "Its messages go from the app of each member."
    static let deleteConfirm = "Delete"
    static let newChat = "New chat"
    static let namePrompt = "Chat name"

    /// This person can make a chat in the team.
    static func makes(_ room: TeamRoom) -> Bool {
        room.status == .active && (room.canMakeChats ?? room.canManageChats) == true
    }

    /// This person can rename and delete the chat.
    static func changes(_ chat: TeamNamedChat, in room: TeamRoom) -> Bool {
        room.status == .active && (chat.mine ?? room.canManageChats) == true
    }

    /// The section "Chats" of the Team screen shows while the team has a named chat, or while this person can make one.
    static func showsSection(_ room: TeamRoom) -> Bool { !room.namedChats.isEmpty || makes(room) }
}

/// One direct chat of a room, from `directs` of the list of the teams: the other member, its last name, the unread
/// count and the newest message. A chat with a member that left stays.
struct TeamDirect: Decodable, Identifiable, Equatable, Sendable {
    var member: String
    var memberName: String? = nil
    var unread: Int? = nil
    var lastMessage: TeamLastMessage? = nil
    /// The person pinned the chat, so it shows with the pinned chats at the top of the list (TeamChatPin). Nil from
    /// a service that knows no pin of a direct chat.
    var pinned: Bool? = nil

    var id: String { member }
}

/// One direct chat of this person with a bot of the room, from `bot_directs` of the list of the teams: the team bot
/// ID, its last name, the unread count, the newest message, and who types. A chat with a bot that left stays. An
/// older service sends no `bot_directs`.
struct TeamBotDirect: Decodable, Identifiable, Equatable, Sendable {
    var bot: String
    var botName: String? = nil
    /// The member ID of the Mac of the bot, and its last name. The app does not show them.
    var member: String? = nil
    var memberName: String? = nil
    var unread: Int? = nil
    var lastMessage: TeamLastMessage? = nil
    /// The bot types in the chat (docs/team-log.md, "The Mac for a team only", rule 12): the seconds that were left
    /// when the Mac sent the list, as one subject of the form of the Team chat. Nil while the bot does not type.
    var typing: TeamTypingList? = nil
    /// The person pinned the chat, so it shows with the pinned chats at the top of the list (TeamChatPin). Nil from
    /// a service that knows no pin of a direct chat.
    var pinned: Bool? = nil

    var id: String { bot }

    init(bot: String, botName: String? = nil, member: String? = nil, memberName: String? = nil, unread: Int? = nil,
         lastMessage: TeamLastMessage? = nil, typing: TeamTypingList? = nil, pinned: Bool? = nil) {
        self.bot = bot
        self.botName = botName
        self.member = member
        self.memberName = memberName
        self.unread = unread
        self.lastMessage = lastMessage
        self.typing = typing
        self.pinned = pinned
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        bot = try container.decode(String.self, forKey: .bot)
        botName = try? container.decodeIfPresent(String.self, forKey: .botName)
        member = try? container.decodeIfPresent(String.self, forKey: .member)
        memberName = try? container.decodeIfPresent(String.self, forKey: .memberName)
        unread = try? container.decodeIfPresent(Int.self, forKey: .unread)
        lastMessage = try? container.decodeIfPresent(TeamLastMessage.self, forKey: .lastMessage)
        pinned = try? container.decodeIfPresent(Bool.self, forKey: .pinned)
        // A value that is not a number of seconds shows nobody.
        typing = (try? container.decodeIfPresent(Double.self, forKey: .typing)).flatMap { seconds in
            seconds.map { TeamTypingList(items: [TeamTyping(member: "", bot: bot, botName: botName, seconds: $0)]) }
        }
    }

    private enum CodingKeys: String, CodingKey {
        case bot, botName, member, memberName, unread, lastMessage, typing, pinned
    }
}

/// The other side of a direct chat, as the chat and its row show it: a person of the team, or a bot of the team.
struct TeamDirectPeer: Equatable, Sendable {
    /// The member ID of a person, or the team bot ID of a bot.
    let member: String
    /// The member entry while the person is in the team. Its face comes from it. Nil for a bot.
    let entry: TeamMember?
    let name: String
    /// The Mac can send a direct message to the person or the bot now.
    let canReceive: Bool
    /// The other side is a bot. `botEntry` is its item of `bots` while the team has the bot: its face comes from it.
    var isBot = false
    var botEntry: TeamRoomBot? = nil

    /// The line that takes the place of the composer when the person cannot write to the other side. A bot that is
    /// still in the team does not answer now.
    var closedLine: String {
        isBot && botEntry != nil ? TeamDirectText.silent(name) : TeamDirectText.gone(name)
    }
}

/// The texts of a direct chat that a person reads, in one place.
enum TeamDirectText {
    static func gone(_ name: String) -> String { name + " is no longer in this team." }
    static func silent(_ name: String) -> String { name + " does not answer now." }
    static func message(_ name: String) -> String { "Message " + name }
    static let opens = "Opens a direct chat"
    /// The name of a bot that the Mac never named, in a chat that the app has without the list.
    static let formerBot = "Former agent"
}

extension TeamRoom {
    /// The member that this person can send a direct message to now: another person whose `direct` is true. The
    /// service sets `direct` only for a member that can get one, in an active team. Nil for each other member, for an
    /// older service, and for a member that is not in the list. This is the one place of that rule: the arrow of the
    /// Team screen, the name above a message and the composer of a direct chat read it.
    func directMember(_ member: String?) -> TeamMember? {
        memberList.first { $0.member == member && $0.direct == true && $0.thisMac != true && !$0.isBotOnly }
    }

    /// The other person of a direct chat. The name comes from the member list, else from the list of the direct
    /// chats, which keeps the last name of a member that left.
    func directPeer(_ member: String) -> TeamDirectPeer {
        let entry = memberList.first { $0.member == member }
        let name = entry?.name ?? directList.first { $0.member == member }?.memberName ?? TeamNames.formerMember
        return TeamDirectPeer(member: member, entry: entry, name: name, canReceive: directMember(member) != nil)
    }

    var directList: [TeamDirect] { directs ?? [] }
    var botDirectList: [TeamBotDirect] { botDirects ?? [] }

    /// The bot that this person can send a direct message to now: a bot of another Mac that answers in the team
    /// (`open`) and whose `direct` is true. The service sets `direct` only for a bot that can get one, in an active
    /// team. Nil for each other bot, also a bot of pages only, for an older service, and for a bot that is not in the
    /// list. This is the one place of that rule: the arrow of the Team screen, the name above a message and the
    /// composer of a direct chat with a bot read it.
    func directBot(_ id: String?) -> TeamRoomBot? {
        botList.first { $0.id == id && $0.isOpen && $0.direct == true && $0.thisMac != true }
    }

    /// The bot of a direct chat. The name comes from the list of the bots, else from the list of the direct chats with
    /// a bot, which keeps the last name of a bot that left.
    func botPeer(_ id: String) -> TeamDirectPeer {
        let entry = botList.first { $0.id == id }
        let name = entry?.name ?? botDirectList.first { $0.bot == id }?.botName ?? TeamDirectText.formerBot
        return TeamDirectPeer(member: id, entry: nil, name: name, canReceive: directBot(id) != nil, isBot: true,
                              botEntry: entry)
    }

    /// The other side of a direct chat of this room, or nil for the Team chat and a named chat.
    func peer(of chat: TeamChatKey) -> TeamDirectPeer? {
        if let member = chat.member { return directPeer(member) }
        return chat.bot.map(botPeer)
    }

    /// The direct chats with a bot of this room that the Chats list and the Mac section "Bots" show, by the rule of
    /// `listedDirects`: each chat of `botDirects`, and each direct chat with a bot of this room that the app has with
    /// a message that `botDirects` does not have yet. An older service sends no `bot_directs`, so its room has none.
    func listedBotDirects(local: [TeamChatKey: TeamLastMessage]) -> [TeamBotDirect] {
        guard let botDirects else { return [] }
        let listed = Set(botDirects.map(\.bot))
        let added = local.compactMap { chat, last -> TeamBotDirect? in
            guard chat.room == room, let bot = chat.bot, !listed.contains(bot) else { return nil }
            return TeamBotDirect(bot: bot, lastMessage: last)
        }
        return botDirects + added.sorted { $0.bot < $1.bot }
    }

    /// Who types in the chat at `date`: the Team chat or a named chat (`typing` of the room), or a direct chat with a
    /// bot (`typing` of its item). A direct chat with a person shows nobody, and a team that is not active shows
    /// nobody.
    func typingList(of chat: TeamChatKey) -> TeamTypingList? {
        if chat.member != nil { return nil }
        if let bot = chat.bot { return botDirectList.first { $0.bot == bot }?.typing }
        return typing
    }

    /// The direct chats of this room that the Chats list and the Mac section "People" show. This is the one place of
    /// that rule: each chat of `directs`, and each direct chat of this room that the app has with a message that
    /// `directs` does not have yet. Such a chat has a first message that did not send, or a message that the Mac
    /// saved after the last list. Its row has no unread count. A chat of `directs` keeps the row of the Mac. An older
    /// service sends no `directs`, so its room has no direct chat, also with unsent messages in the cache.
    /// `local` is the newest message of each chat of the store (AppStore.newestLocalMessages).
    func listedDirects(local: [TeamChatKey: TeamLastMessage]) -> [TeamDirect] {
        guard let directs else { return [] }
        let listed = Set(directs.map(\.member))
        let added = local.compactMap { chat, last -> TeamDirect? in
            guard chat.room == room, let member = chat.member, !listed.contains(member) else { return nil }
            return TeamDirect(member: member, lastMessage: last)
        }
        return directs + added.sorted { $0.member < $1.member }
    }
}

/// The newest message of a team, for its row in the Chats list. `text` is the start of the message.
struct TeamLastMessage: Decodable, Equatable, Sendable {
    var first: Int? = nil
    var member: String? = nil
    var memberName: String? = nil
    /// True for a message of this Mac, also of a bot of this Mac. An older service sends none.
    var thisMac: Bool? = nil
    var bot: String? = nil
    var botName: String? = nil
    var text: String? = nil
    var createdAt: String? = nil

    /// A message of a bot. An older service can send the name of the bot without its ID.
    var isBot: Bool { bot != nil || botName != nil }
    /// A message of this Mac's person, as TeamMessage.isOwn. A bot of this Mac writes as itself, not as the person.
    var isOwn: Bool { thisMac == true && !isBot }
    /// The name of the writer that the message has: the bot for a message of a bot, else the member. Nil without one.
    var writerName: String? { isBot ? botName : memberName }
}

/// The answered message that a message quotes: the start of its text.
struct TeamMessageQuote: Codable, Equatable, Sendable {
    var id: String? = nil
    /// True for a message of this Mac. A quote in a direct chat has it instead of a member.
    var thisMac: Bool? = nil
    var member: String? = nil
    var memberName: String? = nil
    var bot: String? = nil
    var botName: String? = nil
    var text: String? = nil
}

/// One message of the Team chat. `bot` is the `t-<room>-<entry>` ID of the team bot that wrote it.
struct TeamMessage: Decodable, Identifiable, Equatable, Sendable {
    var id: String
    var first: Int
    var member: String? = nil
    var memberName: String? = nil
    var thisMac: Bool? = nil
    var bot: String? = nil
    var botName: String? = nil
    var text: String
    var replyTo: String? = nil
    var reply: TeamMessageQuote? = nil
    var mentions: [String]? = nil
    var createdAt: String
    var editedAt: String? = nil
    /// The page that a message of a direct chat with a bot is about. The chat shows it as a quote above the text.
    var page: TeamAboutPage? = nil
    /// The reactions on the message, in the order of TeamReactions.all. Nil from a Mac without reactions.
    var reactions: [TeamReaction]? = nil
    /// The preview of the first link of the text, that the app of the writer made. Nil for a message without one.
    var preview: TeamLinkPreview? = nil
    /// True when the Mac sent the key `preview`, also as null. A Mac without link previews sends no key.
    var previewKey = false
    /// The files of the message, in the order of the writer (docs/team-log.md, "Files"). Empty without files.
    var files: [TeamFile] = []
    /// True when the Mac sent the key `files`, also as an empty list. A Mac without files sends no key.
    var filesKey = false
    /// The alert of a message of an agent: its type and its level (docs/team-log.md, "Alerts"). Nil for a plain
    /// message, and from a Mac without alerts.
    var alert: TeamAlert? = nil
    /// The first message of the thread of this message in its chat (docs/team-log.md, "Inbox chats"). Nil from a Mac
    /// without threads.
    var thread: String? = nil

    /// A message of this Mac's person. A bot of this Mac writes as itself, not as the person.
    var isOwn: Bool { thisMac == true && bot == nil }
    var isEdited: Bool { editedAt != nil }

    /// The emoji of this person on the message, or nil.
    var ownReaction: String? { reactions?.first { $0.mine == true }?.emoji }

    /// The message with the reaction of `member` (this person) set to `emoji`, as the Mac makes it. An empty emoji
    /// takes the reaction back. The chat shows it while the Mac writes the change.
    func reacting(_ emoji: String, as member: String) -> TeamMessage {
        var copy = self
        var items = (reactions ?? []).map { item in
            var item = item
            item.members.removeAll { $0 == member }
            item.mine = false
            return item
        }
        if !emoji.isEmpty {
            if let index = items.firstIndex(where: { $0.emoji == emoji }) {
                items[index].members.append(member)
                items[index].mine = true
            } else {
                items.append(TeamReaction(emoji: emoji, members: [member], mine: true))
            }
        }
        copy.reactions = items.filter { !$0.members.isEmpty }.sorted {
            (TeamReactions.all.firstIndex(of: $0.emoji) ?? .max) < (TeamReactions.all.firstIndex(of: $1.emoji) ?? .max)
        }
        return copy
    }
}

extension TeamMessage {
    /// The fields of the synthesized decode, and `preview`: a preview that does not fit the rules is left out, and the
    /// message stays.
    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(String.self, forKey: .id)
        first = try container.decode(Int.self, forKey: .first)
        member = try container.decodeIfPresent(String.self, forKey: .member)
        memberName = try container.decodeIfPresent(String.self, forKey: .memberName)
        thisMac = try container.decodeIfPresent(Bool.self, forKey: .thisMac)
        bot = try container.decodeIfPresent(String.self, forKey: .bot)
        botName = try container.decodeIfPresent(String.self, forKey: .botName)
        text = try container.decode(String.self, forKey: .text)
        replyTo = try container.decodeIfPresent(String.self, forKey: .replyTo)
        reply = try container.decodeIfPresent(TeamMessageQuote.self, forKey: .reply)
        mentions = try container.decodeIfPresent([String].self, forKey: .mentions)
        createdAt = try container.decode(String.self, forKey: .createdAt)
        editedAt = try container.decodeIfPresent(String.self, forKey: .editedAt)
        page = try container.decodeIfPresent(TeamAboutPage.self, forKey: .page)
        reactions = try container.decodeIfPresent([TeamReaction].self, forKey: .reactions)
        previewKey = container.contains(.preview)
        // A preview of a wrong shape decodes to nil. The explicit type keeps one level of optional in each Swift mode.
        let decoded: TeamLinkPreview? = try? container.decodeIfPresent(TeamLinkPreview.self, forKey: .preview)
        preview = decoded?.fitting(in: text)
        // A missing key means a Mac without files. A file that the app cannot read drops only that file.
        filesKey = container.contains(.files)
        files = ((try? container.decodeIfPresent([Lossy<TeamFile>].self, forKey: .files)) ?? nil)?
            .compactMap(\.value) ?? []
        // An alert of a wrong shape, or of a level that this app does not know, decodes to nil: a plain message.
        let decodedAlert: TeamAlert? = try? container.decodeIfPresent(TeamAlert.self, forKey: .alert)
        alert = bot == nil ? nil : decodedAlert
        thread = try? container.decodeIfPresent(String.self, forKey: .thread)
    }

    private enum CodingKeys: String, CodingKey {
        case id, first, member, memberName, thisMac, bot, botName, text, replyTo, reply, mentions, createdAt, editedAt
        case page, reactions, preview, files, alert, thread
    }
}

/// The preview of the first link in a message of a person: the address as the text has it, the title and the name of
/// the site. The app of the writer reads the page and sends these texts with the message. A
/// reader shows them and loads nothing.
struct TeamLinkPreview: Codable, Equatable, Sendable {
    var url: String
    var title: String
    var site: String

    /// The limits of the Mac, in Unicode scalars, as the service counts.
    static let urlLimit = 2000
    static let titleLimit = 200
    static let siteLimit = 100

    init(url: String, title: String, site: String) {
        self.url = url
        self.title = title
        self.site = site
    }

    /// The preview of a page that the loader read for the link `url` of a draft. A title or a site name of a page can
    /// have line breaks and runs of spaces: each run becomes one space.
    init(url: String, page: LinkPreview) {
        self.init(url: url, title: Self.oneLine(page.title), site: Self.oneLine(page.site))
    }

    /// The preview as the Mac takes it: the title and the site trimmed, then cut to their limits. Nil when a rule still
    /// fails, so the message goes without a preview: an address that is not `http` or `https`, that `text` does not
    /// have exactly, or that is too long, an empty title or site, or a line break.
    func fitting(in text: String) -> TeamLinkPreview? {
        let title = Self.cut(title, Self.titleLimit)
        let site = Self.cut(site, Self.siteLimit)
        guard Self.fits(url, Self.urlLimit), Self.fits(title, Self.titleLimit), Self.fits(site, Self.siteLimit),
              url.hasPrefix("https://") || url.hasPrefix("http://"), text.contains(url) else { return nil }
        return TeamLinkPreview(url: url, title: title, site: site)
    }

    /// The address that a tap opens.
    var address: URL? {
        URL(string: url).flatMap { ["http", "https"].contains($0.scheme?.lowercased()) ? $0 : nil }
    }

    /// What VoiceOver reads for the card of the preview.
    var spoken: String { "Link preview: " + title + ", " + site }

    private static func fits(_ value: String, _ limit: Int) -> Bool {
        (1...limit).contains(value.unicodeScalars.count) && !value.unicodeScalars.contains { scalar in
            CharacterSet.newlines.contains(scalar) || scalar.properties.generalCategory == .control
        }
    }

    /// The trimmed text, cut after the last whole character that fits in `limit` Unicode scalars, and trimmed again.
    private static func cut(_ text: String, _ limit: Int) -> String {
        var kept = ""
        var count = 0
        for character in text.trimmingCharacters(in: .whitespacesAndNewlines) {
            count += character.unicodeScalars.count
            guard count <= limit else { break }
            kept.append(character)
        }
        return kept.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private static func oneLine(_ text: String) -> String {
        text.split(whereSeparator: { $0.isWhitespace || $0.isNewline }).joined(separator: " ")
    }
}

/// The first link of a draft: the address as the draft has it, and the address that the loader reads.
struct TeamDraftLink: Hashable, Sendable {
    let text: String
    let url: URL

    /// The first `http` or `https` link of the text, with the link finder of the app. Nil when the text has none, and
    /// when the first link is not a public https page (TranscriptPresentation.isPublicWebAddress): the app loads no
    /// other page.
    static func first(in text: String) -> TeamDraftLink? {
        guard text.contains("http"),
              let detector = try? NSDataDetector(types: NSTextCheckingResult.CheckingType.link.rawValue) else { return nil }
        for match in detector.matches(in: text, range: NSRange(text.startIndex..., in: text)) {
            guard let range = Range(match.range, in: text), let url = match.url else { continue }
            let link = String(text[range])
            guard link.hasPrefix("https://") || link.hasPrefix("http://") else { continue }
            return TranscriptPresentation.isPublicWebAddress(url) ? TeamDraftLink(text: link, url: url) : nil
        }
        return nil
    }
}

/// When the composer reads the page of a link: after a pause in typing, so a link that the person still types does
/// not load.
enum TeamComposerPreview {
    static let pause = Duration.milliseconds(600)

    /// The preview of `link` after the pause. Nil when the task ended in the pause (the link changed), and for a page
    /// without a title.
    @MainActor
    static func load(_ link: TeamDraftLink, pause: Duration = pause,
                     loader: @MainActor (URL) async -> LinkPreview?) async -> TeamLinkPreview? {
        try? await Task.sleep(for: pause)
        guard !Task.isCancelled, let page = await loader(link.url) else { return nil }
        return TeamLinkPreview(url: link.text, page: page)
    }
}

/// A reaction of this person on its way to the Mac: the emoji, empty to take it back, and the member ID of the person.
struct TeamOwnReaction: Equatable, Sendable {
    let emoji: String
    let member: String
}

/// One emoji on a message and the members that chose it, in the order of the log (docs/team-log.md, "Reactions").
/// `mine` is true when this person is one of them.
struct TeamReaction: Decodable, Equatable, Sendable {
    var emoji: String
    var members: [String] = []
    var mine: Bool? = nil

    init(emoji: String, members: [String], mine: Bool? = nil) {
        self.emoji = emoji
        self.members = members
        self.mine = mine
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        emoji = try container.decode(String.self, forKey: .emoji)
        members = (try? container.decodeIfPresent([String].self, forKey: .members)) ?? []
        mine = try? container.decodeIfPresent(Bool.self, forKey: .mine)
    }

    private enum CodingKeys: String, CodingKey { case emoji, members, mine }
}

/// The reactions of the team chats, as in WhatsApp: six emoji, one for each person on a message.
enum TeamReactions {
    /// The order of the service. The heart has the variation selector 16.
    static let all = ["👍", "❤️", "😂", "😮", "😢", "🙏"]
    static let names = ["thumbs up", "heart", "laugh", "surprise", "sad", "thanks"]
    static func name(_ emoji: String) -> String { all.firstIndex(of: emoji).map { names[$0] } ?? emoji }

    /// The emoji to send for a tap: the tapped one, or an empty text that takes it back when the person has it.
    static func value(tapping emoji: String, on message: TeamMessage) -> String {
        message.ownReaction == emoji ? "" : emoji
    }

    /// The menu and VoiceOver name of the action of an emoji.
    static func action(_ emoji: String, on message: TeamMessage) -> String {
        (message.ownReaction == emoji ? "Remove " : "React with ") + name(emoji)
    }

    /// True when the chat offers reactions on the row: a saved message, in a chat where the person can write, from a
    /// Mac with reactions. Not in a direct chat with a bot: nobody else sees a reaction there, and the bot does not
    /// read it.
    static func offered(on row: TeamChatRow, in chat: TeamChatKey, canWrite: Bool) -> Bool {
        guard canWrite, chat.bot == nil, let message = row.message else { return false }
        return message.reactions != nil
    }
}

/// The reactions under a bubble: each emoji with a member, in the fixed order, and the number of people when more than
/// one person reacted (`👍❤️ 3`).
struct TeamReactionSummary: Equatable {
    let emoji: [String]
    let count: Int

    init?(_ reactions: [TeamReaction]?) {
        let shown = (reactions ?? []).filter { TeamReactions.all.contains($0.emoji) && !$0.members.isEmpty }
        guard !shown.isEmpty else { return nil }
        emoji = TeamReactions.all.filter { emoji in shown.contains { $0.emoji == emoji } }
        count = shown.reduce(0) { $0 + $1.members.count }
        spoken = "Reactions: " + TeamReactions.all.compactMap { emoji in
            shown.first { $0.emoji == emoji }.map { "\($0.members.count) " + TeamReactions.name(emoji) }
        }.joined(separator: ", ")
    }

    /// What VoiceOver reads: "Reactions: 2 thumbs up, 1 heart".
    let spoken: String
}

/// One person in the list of the reactions on a message.
struct TeamReactionPerson: Identifiable, Equatable {
    let member: String
    let emoji: String
    let name: String
    let own: Bool
    var id: String { member }

    /// The people of the reactions: this person first, as "You", then the others in the order of the emoji and of the
    /// log. A member that is no longer in the team reads "Former member". `peer` names the other person of a direct
    /// chat.
    static func list(_ reactions: [TeamReaction]?, room: TeamRoom, peer: TeamDirectPeer? = nil) -> [TeamReactionPerson] {
        let own = room.ownMember?.member
        var people: [TeamReactionPerson] = []
        for emoji in TeamReactions.all {
            for item in reactions ?? [] where item.emoji == emoji {
                for member in item.members where !people.contains(where: { $0.member == member }) {
                    let mine = member == own
                    let name = mine ? "You" : peer.flatMap { $0.member == member ? $0.name : nil }
                        ?? room.memberList.first { $0.member == member }?.name ?? TeamNames.formerMember
                    people.append(TeamReactionPerson(member: member, emoji: emoji, name: name, own: mine))
                }
            }
        }
        return people.filter(\.own) + people.filter { !$0.own }
    }
}

/// Which message of a chat has the action "Delete", and the words of the one confirmation (backend/coconut/
/// team_messages.py, `team_unsend`). The person deletes an own message. In the Team chat, the admin of an active team
/// also deletes a message of another person or of a bot: `can_delete_messages` of the service is the one rule, so an
/// older service shows no action. A direct chat keeps the rule of an own message only.
enum TeamMessageDeletion {
    /// The words are true for each message that has the action: the message goes for each member of the chat.
    static let title = "Delete this message for everyone?"
    static let confirm = "Delete"

    static func allows(_ message: TeamMessage, in room: TeamRoom, direct: Bool) -> Bool {
        if message.isOwn { return true }
        return !direct && room.status == .active && room.canDeleteMessages == true
    }
}

/// The page that a message is about, from `page` of a message of a direct chat with a bot: the Library ID and the title
/// while the Library of the Mac shows the page, and both nil for a page that no longer shows.
struct TeamAboutPage: Codable, Equatable, Sendable {
    var id: String? = nil
    var title: String? = nil

    /// The quote of the page, in the form of the quote of a page in the chat of an own bot. A page that is gone has no
    /// ID, so its quote opens nothing.
    var quote: MessageReference {
        MessageReference(messageId: "", text: id == nil ? PageQuoteText.gone : title ?? "", author: "Library",
                         role: "document", documentId: id)
    }
}

extension TeamAboutPage {
    /// A page of the Library as the subject of a message: "Chat about this page".
    init(_ document: BotDocument) {
        self.init(id: document.id, title: document.title)
    }

    /// What a tap on the quote of the page does: it opens the page in the Library, with `openDocument` where the
    /// window sets it, else with a push of the page. Nil for a page that is gone, so its quote is no button.
    func open(openDocument: ((String) -> Void)?, pushRoute: ((any Hashable) -> Void)?) -> (() -> Void)? {
        guard let id else { return nil }
        return { if let openDocument { openDocument(id) } else { pushRoute?(DocumentRoute(id: id)) } }
    }
}

/// What a message row of a chat of a team shows above its text: the Library page that the message is about, else the
/// message that it answers. A page goes first, because a message with a page answers no other message.
enum TeamRowQuote: Equatable {
    case page(TeamAboutPage)
    /// The ID of the answered message.
    case reply(String)

    init?(message: TeamMessage?, pending: TeamPendingMessage?) {
        if let page = message?.page ?? pending?.page { self = .page(page) }
        else if let id = message?.replyTo ?? pending?.replyTo { self = .reply(id) }
        else { return nil }
    }
}

/// The composer of a chat of a team: the draft, and the reply, the Library page or the edit above the field. The view
/// shows it, and each change goes through a function here.
struct TeamComposerState: Equatable {
    var draft = ""
    /// The count of the drafts that the functions here set in place of the text of the field. The composer keeps a
    /// caret only for the draft that the field holds (TeamChatComposer.caret).
    private(set) var replaced = 0
    /// The reply or the Library page that the composer quotes above its field.
    var quote: TeamComposerQuote?
    /// The sent message that the person edits. An edit shows no quote.
    var editing: TeamMessage?
    /// The preview of the first link of the draft, while it is ready and the person did not remove it. It goes with
    /// the send. An edit has none.
    var linkPreview: TeamLinkPreview?
    /// The link whose preview the person removed. It stays removed until the first link of the draft changes.
    var removedLink: String?
    /// The drafts on the Mac that go with the next message, in the order of the picks. A chip above the field shows
    /// each one.
    var files: [TeamFile] = []
    /// The people whose names the draft has without `@` and whose chip the person removed (BotMentions.namedPeople).
    /// The message does not name them. The list ends with the draft.
    var unnamed: Set<String> = []
    /// The picked files from the moment of the pick until the Mac has their drafts: a photo that still loads, the fit
    /// step and the upload. The plus control shows the hourglass meanwhile, and Send is off.
    var uploads = OrderedUploads<TeamFile>()
    var uploading: Int { uploads.count }

    /// One more file fits the message: the drafts and the uploads count.
    var canAddFile: Bool { files.count + uploading < TeamFileRules.limit }

    /// A pick: its place among the files. Nil when the message already has the most files: the composer then says
    /// why.
    mutating func startUpload() -> UUID? {
        guard canAddFile else { return nil }
        return uploads.start()
    }

    /// An upload ended: the draft of the Mac, or nil for a failure. The drafts take the order of the picks, also when
    /// a later upload ends first.
    mutating func finishUpload(_ id: UUID, _ file: TeamFile?) {
        files += uploads.finish(id, file)
    }

    /// The cross of a chip: the draft goes from the message. Returns it, so the Mac can drop it.
    mutating func removeFile(_ id: String) -> TeamFile? {
        guard let index = files.firstIndex(where: { $0.id == id }) else { return nil }
        return files.remove(at: index)
    }

    /// Send is on: a text, or at least one file for a new message, and no upload on its way. An edit needs a text,
    /// except for a message with files, which the Mac takes with an empty text.
    func canSend(enabled: Bool) -> Bool {
        guard enabled, uploading == 0 else { return false }
        let hasText = !draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        if let editing { return hasText || !editing.files.isEmpty }
        return hasText || !files.isEmpty
    }

    /// A reply takes the place of a page and of an edit.
    mutating func reply(to message: TeamMessage) {
        editing = nil
        quote = .reply(message)
    }

    /// An edit takes the place of a reply, of a page and of a link preview. The draft is the text of the message.
    mutating func edit(_ message: TeamMessage) {
        quote = nil
        linkPreview = nil
        unnamed = []
        editing = message
        draft = message.text
        replaced += 1
    }

    /// "Chat about this page": the page takes the place of a reply and of an edit. An edit takes its draft with it.
    mutating func ask(about page: TeamAboutPage) {
        if editing != nil { cancelEdit() }
        quote = .page(page)
    }

    /// An edit that the Mac did not take comes back with its text, unless the person typed something new or started
    /// another edit. Only the edit comes back: a reply or a page that the person set in the meantime stays.
    mutating func restore(edit message: TeamMessage, text: String) {
        guard draft.isEmpty, editing == nil else { return }
        editing = message
        draft = text
        replaced += 1
    }

    mutating func cancelEdit() {
        editing = nil
        draft = ""
        replaced += 1
    }

    /// The cross of the quote: "Cancel reply" or "Remove the page".
    mutating func removeQuote() { quote = nil }

    /// The person can no longer write in the chat: the closed line takes the place of the composer, and the page goes.
    mutating func close() {
        if quote?.page != nil { quote = nil }
    }

    /// The chat removed a message: an edit or a reply of it goes.
    mutating func removed(_ id: String) {
        if editing?.id == id { cancelEdit() }
        if quote?.reply?.id == id { quote = nil }
    }

    /// The store saved the new message: the draft, the quote, the preview and the files go.
    mutating func sent() {
        draft = ""
        replaced += 1
        quote = nil
        linkPreview = nil
        removedLink = nil
        files = []
        unnamed = []
    }

    /// The first link of the draft is now `link`, or the draft has none. The preview of another link goes at once, and
    /// a removal of another link ends.
    mutating func linkChanged(to link: String?) {
        if linkPreview?.url != link { linkPreview = nil }
        if removedLink != link { removedLink = nil }
    }

    /// The page of `link` loaded. Its preview shows while the draft still has that link first, the person did not
    /// remove it, and no edit started. Nil (a page without a title) shows nothing.
    mutating func previewLoaded(_ preview: TeamLinkPreview?, for link: String) {
        guard editing == nil, removedLink != link, TeamDraftLink.first(in: draft)?.text == link else { return }
        linkPreview = preview
    }

    /// "Remove preview": the message goes without it.
    mutating func removePreview() {
        removedLink = linkPreview?.url
        linkPreview = nil
    }
}

/// What the composer of a chat of a team quotes above its field: a message that the person answers, or a Library page
/// that the message is about. A reply and a page do not go together: the newer one takes the place of the other, as in
/// the chat of an own bot.
enum TeamComposerQuote: Equatable {
    case reply(TeamMessage)
    case page(TeamAboutPage)

    var reply: TeamMessage? { if case .reply(let message) = self { message } else { nil } }
    var page: TeamAboutPage? { if case .page(let page) = self { page } else { nil } }
}

extension TeamRooms {
    /// The direct chat that "Chat about this page" opens for a page of a team bot: the chat with the bot of the page,
    /// while this person can send the bot a direct message (TeamRoom.directBot). Nil for a page of a bot of this Mac,
    /// which has the chat of its own bot.
    func directChat(about document: BotDocument) -> TeamChatKey? {
        guard let team = document.team, let room = rooms.first(where: { $0.room == team.room }),
              let bot = room.directBot(document.botId) else { return nil }
        return TeamChatKey(room: room.room, bot: bot.id)
    }
}

/// The chat that "Chat about this page" opens for a page of the Library: the chat of a bot of this Mac, or the direct
/// chat with the team bot of a team page (TeamRooms.directChat). Nil for each other page, so its menu has no item.
enum DocumentChatTarget: Equatable {
    /// The ID of a bot of this Mac.
    case bot(String)
    case team(TeamChatKey)

    init?(_ document: BotDocument, bots: [Bot], team: TeamRooms?) {
        if bots.contains(where: { $0.id == document.botId }) { self = .bot(document.botId) }
        else if let chat = team?.directChat(about: document) { self = .team(chat) }
        else { return nil }
    }
}

/// One page of the chat, newest first. `before` is the `first` to ask for the next older page, or nil.
struct TeamMessagePage: Decodable, Sendable {
    var messages: [TeamMessage]
    var before: Int?
    /// The alerts of the whole chat, for its filter. Only the newest page has them, and only from a Mac with alerts.
    var alerts: TeamAlertSummary?

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        messages = (try container.decodeIfPresent([Lossy<TeamMessage>].self, forKey: .messages) ?? []).compactMap(\.value)
        before = try? container.decodeIfPresent(Int.self, forKey: .before)
        // Counts of a wrong shape decode to nil, and the chat then shows no filter.
        let decoded: TeamAlertSummary? = try? container.decodeIfPresent(TeamAlertSummary.self, forKey: .alerts)
        alerts = decoded
    }

    private enum CodingKeys: String, CodingKey { case messages, before, alerts }
}

/// A value that decodes to nil when its JSON does not fit, so one bad item does not fail the list.
private struct Lossy<Value: Decodable & Sendable>: Decodable, Sendable {
    let value: Value?
    init(from decoder: Decoder) throws { value = try? Value(from: decoder) }
}

struct TeamMessageAnswer: Decodable, Sendable {
    var message: TeamMessage
}

struct TeamReadAnswer: Decodable, Sendable {
    var unread: Int? = nil
}

struct TeamDeleteAnswer: Decodable, Sendable {
    var id: String
}

/// A message of this person that is on its way to the Mac, or that did not send. The ID is the `Idempotency-Key` of
/// each try, so the Mac writes the message one time, also when an earlier try reached it without an answer.
struct TeamPendingMessage: Codable, Identifiable, Equatable, Sendable {
    let id: String
    let text: String
    let replyTo: String?
    let reply: TeamMessageQuote?
    let createdAt: String
    var failed = false
    /// The ID of each team bot and each person that the text names. Nil for a message without a mention, and for a
    /// message that an older app saved.
    var mentions: [String]? = nil
    /// The Library page that the message is about, in a direct chat with a bot. Nil for each other message, and for a
    /// message that an older app saved.
    var page: TeamAboutPage? = nil
    /// The preview of the first link of the text. Nil for a message without one, and for a message that an older app
    /// saved.
    var preview: TeamLinkPreview? = nil
    /// The drafts that the message sends, with the items that the Mac answered for them. Their bytes stay on the phone
    /// until the Mac confirms the send, so the row shows them at once. Nil for a message without files, and for a
    /// message that an older app saved.
    var files: [TeamFile]? = nil

    var idempotencyKey: String { id }

    /// The same message for a new try: the same key.
    var retried: TeamPendingMessage {
        var next = self
        next.failed = false
        return next
    }

    /// A message that was on its way when the app ended did not send for sure. The person decides to try again.
    var afterRestart: TeamPendingMessage {
        var restored = self
        restored.failed = true
        return restored
    }
}

/// The part of the chat of one team that the app has: the newest messages and the older pages that the person asked
/// for, the messages on their way, and the edits and removals that the Mac did not answer yet.
struct TeamChat: Equatable, Sendable {
    /// Oldest first, by `first`. The Mac sorts a chat by `first`, so an edit keeps its place.
    var messages: [TeamMessage] = []
    /// The `first` of the next older page. Nil when the chat has its oldest message.
    var before: Int?
    /// True after the first page arrived.
    var loaded = false
    var loadingEarlier = false
    /// The text of the last failed load. The chat shows it only while it has no page.
    var error: String?
    var pending: [TeamPendingMessage] = []
    /// The new text of an edit that the Mac did not answer yet, by message ID.
    var editing: [String: String] = [:]
    /// The messages whose removal the Mac did not answer yet. They do not show.
    var deleting: Set<String> = []
    /// The reaction of this person that the Mac did not answer yet, by message ID: the emoji (empty to take it back)
    /// and the member ID of this person. The rows show it in place of the reaction of the Mac.
    var reacting: [String: TeamOwnReaction] = [:]

    /// A message as the chat shows it: with the reaction on its way.
    func shown(_ message: TeamMessage) -> TeamMessage {
        guard let change = reacting[message.id] else { return message }
        return message.reacting(change.emoji, as: change.member)
    }

    /// The `first` of the newest message that the Mac has.
    var newestFirst: Int? { messages.last?.first }

    /// The Mac of the chat takes link previews: its newest message has the key `preview`. A Mac without previews, and a
    /// chat without a message, give no preview, so the composer shows no bar and sends none.
    var offersPreviews: Bool { messages.last?.previewKey == true }

    /// The Mac of the chat takes files: its newest message has the key `files`. A Mac without files, and a chat without
    /// a message, take none, so the composer shows no control to attach (TeamFileRules.offered).
    var offersFiles: Bool { messages.last?.filesKey == true }

    /// The newest message of the chat in the app, for the row of a direct chat that the list of the Mac does not have
    /// yet: the newest unsent message, else the newest saved message that shows. Nil for a chat without one.
    var newestLocal: TeamLastMessage? {
        if let pending = pending.last {
            return TeamLastMessage(thisMac: true, text: pending.shortText, createdAt: pending.createdAt)
        }
        guard let message = messages.last(where: { !deleting.contains($0.id) }) else { return nil }
        return TeamLastMessage(first: message.first, thisMac: message.thisMac, text: message.shortText,
                               createdAt: message.createdAt)
    }

    /// The alerts of the whole chat, as the newest page of the Mac counted them. Nil from a Mac without alerts, and
    /// then the chat shows no filter (TeamAlertFilters.shows).
    var alerts: TeamAlertSummary?

    /// The lower end of the range of the newest page: the `before` of its answer. Nil when the newest page reaches the
    /// start of the chat. The older pages are the messages under it.
    var newestFloor: Int?

    /// The chat has older pages that the person loaded, under the newest page.
    var hasOlderPages: Bool { loaded && before != newestFloor }

    /// Puts a page into the chat. A page covers a range of `first`: from its oldest message, or from the start when
    /// `before` of the page is nil, up to `requested` (the `before` of the request), or up to the end for the newest
    /// page. In that range the page is the truth: a new message appears, an edit replaces its message, and a message
    /// that the page does not have goes. A message outside the range stays.
    ///
    /// `floor` is for a page that reads a loaded range again: the page covers nothing under it, and the chat keeps its
    /// `before`.
    ///
    /// Returns true when the page started the loaded range again. Each read of the old range is then out of date.
    @discardableResult
    mutating func merge(_ page: TeamMessagePage, requested: Int?, floor: Int? = nil) -> Bool {
        var reset = false
        var lower = page.before
        if let floor {
            lower = max(lower ?? floor, floor)
        } else if requested == nil {
            if loaded, let lower, messages.last.map({ $0.first < lower }) ?? true {
                // More messages came than one page holds, so the chat would have a gap. The page starts it again.
                messages = []
                before = lower
                reset = true
            } else if !loaded || lower == nil {
                before = lower
            }
            // Else the chat keeps its older pages, and their `before`.
            newestFloor = lower
            // The newest page counts the alerts of the whole chat.
            alerts = page.alerts
        } else {
            before = lower
        }
        var seen = Set<String>()
        let incoming = page.messages.filter { message in
            (floor.map { message.first >= $0 } ?? true) && seen.insert(message.id).inserted
        }
        messages.removeAll { message in
            seen.contains(message.id)
                || ((lower.map { message.first >= $0 } ?? true) && (requested.map { message.first < $0 } ?? true))
        }
        messages = (messages + incoming).sorted { ($0.first, $0.id) < ($1.first, $1.id) }
        // A page of the Mac says which messages exist. It is newer than a removal that it has again.
        removed.subtract(seen)
        loaded = true
        return reset
    }

    /// The messages that this person removed. A late answer cannot put one back. Only a page of the Mac can.
    var removed: Set<String> = []

    /// The row of each message that this person sent from this app, by message ID: the row of the message on its way
    /// (TeamChatRow.listID).
    var sentRows: [String: String] = [:]

    /// The Mac answered a message on its way: the message of the Mac takes its place.
    mutating func confirm(_ pendingID: String, as message: TeamMessage) {
        pending.removeAll { $0.id == pendingID }
        sentRows[message.id] = TeamChatRow.pendingRowID(pendingID)
        add(message)
    }

    /// Puts one message that the Mac answered into the chat: a new message, or the new form of an edited one.
    mutating func put(_ message: TeamMessage) {
        guard !removed.contains(message.id) else { return }
        messages.removeAll { $0.id == message.id }
        let index = messages.firstIndex { ($0.first, $0.id) > (message.first, message.id) } ?? messages.endIndex
        messages.insert(message, at: index)
    }

    /// Puts the answer of an edit: only the text, the edited time and the link preview, the fields that an edit
    /// changes. The Mac drops the preview when the new text no longer has its address. The other fields keep what the
    /// chat has, so a late answer does not take away a newer reaction. A message that the chat does not have goes in
    /// whole, as `put` does.
    mutating func putEdit(_ message: TeamMessage) {
        guard let index = messages.firstIndex(where: { $0.id == message.id }) else { return put(message) }
        messages[index].text = message.text
        messages[index].editedAt = message.editedAt
        messages[index].preview = message.preview
    }

    /// The Mac confirmed a reaction of this person: the message that the chat has takes it, as `shown` makes it.
    /// Only the reaction of this person changes. The reactions of the other people stay as the last page has them.
    /// The overlay goes when it has this value. A newer value stays in the overlay, because it still waits.
    mutating func confirmReaction(_ id: String, _ confirmed: TeamOwnReaction) {
        if reacting[id] == confirmed { reacting[id] = nil }
        guard let index = messages.firstIndex(where: { $0.id == id }) else { return }
        messages[index] = messages[index].reacting(confirmed.emoji, as: confirmed.member)
    }

    /// Puts the answer of a send: the message goes in only when the chat does not have it yet. A page that brought
    /// the message after the send is as new as the answer or newer, so that copy stays, with its reactions and its
    /// page.
    mutating func add(_ message: TeamMessage) {
        guard !messages.contains(where: { $0.id == message.id }) else { return }
        put(message)
    }

    mutating func remove(_ id: String) {
        messages.removeAll { $0.id == id }
        removed.insert(id)
    }

    /// Drops the older pages and keeps the newest page, so a chat that opens again reads no stale history.
    mutating func keepNewestPage() {
        guard hasOlderPages, let floor = newestFloor else { return }
        messages.removeAll { $0.first < floor }
        before = floor
    }
}

/// Who wrote a message. A run of messages has one writer.
enum TeamWriter: Hashable, Sendable {
    case you
    case member(String)
    case bot(String)

    init(_ message: TeamMessage) {
        if let bot = message.bot { self = .bot(bot) }
        else if message.thisMac == true { self = .you }
        else { self = .member(message.member ?? "") }
    }
}

/// One row of the chat: a message of the Mac, or a message of this person on its way.
struct TeamChatRow: Identifiable, Equatable, Sendable {
    enum Content: Equatable, Sendable {
        case message(TeamMessage)
        case pending(TeamPendingMessage)
    }

    let id: String
    /// The identity of the row in the list of a Mac. A message that this person sent keeps the identity of its row on
    /// the way. When the Mac answers, the list then changes that row and does not take it away and add a new one, so the
    /// chat does not move.
    let listID: String
    let content: Content
    let writer: TeamWriter
    let createdAt: String
    /// The first row of a calendar day. The day pill shows above it.
    let startsDay: Bool
    /// The first row of a run: messages of one writer on one day with no other writer between them. The name of the
    /// writer shows above it.
    let startsRun: Bool
    /// The message answers the row right above it. One notice of an inbox chat then shows no quote: the answer is
    /// plain from the order (TeamMessageRow).
    var answersRowAbove = false

    var message: TeamMessage? { if case .message(let message) = content { message } else { nil } }

    /// The link preview that the bubble shows: the one of a message of a person, also while it waits to send. A
    /// message of a team agent shows none.
    var linkPreview: TeamLinkPreview? {
        switch content {
        case .message(let message): message.bot == nil ? message.preview : nil
        case .pending(let pending): pending.preview
        }
    }

    var text: String {
        switch content {
        case .message(let message): message.text
        case .pending(let pending): pending.text
        }
    }

    /// The ID of the row of a message on its way.
    static func pendingRowID(_ id: String) -> String { "pending-" + id }

    /// The rows of the chat: the messages without the ones whose removal is on its way, then the messages on their way.
    static func rows(_ chat: TeamChat, calendar: Calendar = .current) -> [TeamChatRow] {
        let shown = chat.messages.filter { !chat.deleting.contains($0.id) }
            .map { (id: $0.id, listID: chat.sentRows[$0.id] ?? $0.id, content: Content.message(chat.shown($0)),
                    writer: TeamWriter($0), createdAt: $0.createdAt) }
        let pending = chat.pending.map {
            (id: pendingRowID($0.id), listID: pendingRowID($0.id), content: Content.pending($0), writer: TeamWriter.you,
             createdAt: $0.createdAt)
        }
        var rows: [TeamChatRow] = []
        var previous: (writer: TeamWriter, createdAt: String)?
        for item in shown + pending {
            let startsDay = previous.map { !DaySeparator.sameDay($0.createdAt, item.createdAt, calendar: calendar) } ?? true
            let answered: String? = switch item.content {
            case .message(let message): message.replyTo
            case .pending(let pending): pending.replyTo
            }
            rows.append(TeamChatRow(id: item.id, listID: item.listID, content: item.content, writer: item.writer,
                                    createdAt: item.createdAt, startsDay: startsDay,
                                    startsRun: startsDay || previous?.writer != item.writer,
                                    answersRowAbove: answered != nil && answered == rows.last?.message?.id))
            previous = (item.writer, item.createdAt)
        }
        return rows
    }
}

/// When the app tells the Mac that the person read the chat.
enum TeamReadPosition {
    /// The `first` to post: the newest message, while the chat is on screen and shows it, and only when it is newer
    /// than the position that the app posted or is posting. Nil when the app sends nothing.
    static func toPost(newest: Int?, posted: Int?, visible: Bool, atBottom: Bool) -> Int? {
        guard visible, atBottom, let newest, newest > (posted ?? 0) else { return nil }
        return newest
    }
}

/// The names that the chat shows for a writer.
enum TeamNames {
    static let formerMember = "Former member"

    /// The writer of a quoted message. `ownMember` is the member ID of this Mac. `peer` is the name of the other
    /// person of a direct chat, whose messages have no name of their own.
    static func author(of quote: TeamMessageQuote, ownMember: String?, peer: String? = nil) -> String {
        if let bot = quote.botName ?? quote.bot.map({ _ in "Agent" }) { return bot }
        if quote.thisMac == true { return "You" }
        if let member = quote.member, member == ownMember { return "You" }
        return peer ?? quote.memberName ?? formerMember
    }

    /// The writer of a message of a chat, for a quote of a reply in the composer and for VoiceOver. `peer` as above.
    static func author(of message: TeamMessage, peer: String?) -> String {
        if message.bot != nil { return message.botName ?? "Agent" }
        if message.isOwn { return "You" }
        return peer ?? message.memberName ?? formerMember
    }
}

/// The second line of the row of a team or a direct chat in the Chats list.
enum TeamChatPreview {
    static let empty = "No messages yet"

    /// "Ada: text" for a message of another member, "You: text" for a message of this person, and the name of the bot
    /// for a message of a bot. An older service does not say whose message it is, so its row never says "You". A
    /// direct chat has one other writer, so its row names nobody but "You".
    static func text(_ last: TeamLastMessage?, direct: Bool = false) -> String {
        guard let last, let text = last.text else { return empty }
        let body = TranscriptPresentation.previewText(text)
        if last.isBot { return (last.writerName ?? "Agent") + ": " + body }
        if last.thisMac == true { return "You: " + body }
        if direct { return body }
        return (last.writerName ?? TeamNames.formerMember) + ": " + body
    }

    /// The second line of the row of a team at `date`: who types, in place of the newest message, as a bot row shows a
    /// working phase. Nil for a Mac with an older service, which has no chat.
    static func line(_ room: TeamRoom, at date: Date) -> Line? {
        guard room.hasChat else { return nil }
        if let typing = TeamTypingText.text(room.typingNow(at: date)) { return Line(text: typing, typing: true) }
        return Line(text: text(room.lastMessage), typing: false)
    }

    struct Line: Equatable {
        let text: String
        let typing: Bool
    }
}

/// One person or one bot that types in the Team chat now, from `typing` of the list of the teams (docs/team-log.md,
/// "Typing"). `bot` is the `t-<room>-<entry>` ID of a team bot, and nil for a person. `seconds` is the time that was
/// left when the Mac sent the list.
struct TeamTyping: Decodable, Identifiable, Equatable, Sendable {
    var member: String
    var name: String? = nil
    var bot: String? = nil
    var botName: String? = nil
    var seconds: Double

    var id: String { bot ?? member }

    /// The name that the row shows: the bot for a bot, else the person.
    var shownName: String {
        if bot != nil { return botName ?? "Agent" }
        return name ?? TeamNames.formerMember
    }
}

/// `typing` of a room, and the time when the app got it. Each subject ends `seconds` after that time, so the app hides
/// it without a request. One item that the app cannot read drops only that item.
struct TeamTypingList: Decodable, Equatable, Sendable {
    var items: [TeamTyping]
    var received: Date

    init(items: [TeamTyping], received: Date = .now) {
        self.items = items
        self.received = received
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        items = (try? container.decode([Lossy<TeamTyping>].self))?.compactMap(\.value) ?? []
        received = .now
    }

    /// Two empty lists are the same, also from two reads. A list with a subject has its own ends.
    static func == (lhs: TeamTypingList, rhs: TeamTypingList) -> Bool {
        lhs.items == rhs.items && (lhs.items.isEmpty || lhs.received == rhs.received)
    }

    /// The subjects that still type at `date`, in the order of the Mac: the earliest start first.
    func active(at date: Date) -> [TeamTyping] {
        items.filter { received.addingTimeInterval($0.seconds) > date }
    }

    /// The time when each subject ends, the earliest first. The views look again at these times.
    var ends: [Date] {
        Set(items.map { received.addingTimeInterval($0.seconds) }).sorted()
    }
}

extension TeamRoom {
    /// Who types in the Team chat at `date`. A team that is not active shows nobody.
    func typingNow(at date: Date) -> [TeamTyping] { typingNow(in: chatKey, at: date) }

    /// Who types in a chat of this room at `date` (typingList). A team that is not active shows nobody.
    func typingNow(in chat: TeamChatKey, at date: Date) -> [TeamTyping] {
        status == .active ? typingList(of: chat)?.active(at: date) ?? [] : []
    }
}

/// The text of who types (docs/team-log.md, "Typing"): one name, two names, or the count for three or more. A bot is one
/// subject with its name.
enum TeamTypingText {
    static func text(_ subjects: [TeamTyping]) -> String? {
        let names = subjects.map(\.shownName)
        switch names.count {
        case 0: return nil
        case 1: return names[0] + " is typing"
        case 2: return names[0] + " and " + names[1] + " are typing"
        default: return "\(names.count) people are typing"
        }
    }
}

/// When the composer of the Team chat tells the Mac that the person types: while the person changes a draft that is
/// not empty, at most one time in `interval` seconds. The Mac writes at most one entry in 4 seconds.
struct TeamTypingPace: Equatable, Sendable {
    static let interval: TimeInterval = 5
    private(set) var last: Date?

    /// True when the app calls the Mac now for this draft. The call then counts for the pace.
    mutating func take(draft: String, at date: Date) -> Bool {
        guard !draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return false }
        if let last, date.timeIntervalSince(last) < Self.interval { return false }
        last = date
        return true
    }
}

struct TeamTypingAnswer: Decodable, Sendable {
    var room: String
}

/// One row of the Chats list: a bot, the Team chat or a named chat of a team (TeamRoom.inChat), a direct chat with
/// one person of a team, or a direct chat with one bot of a team.
enum ChatListItem: Identifiable, Equatable {
    case bot(Bot)
    case team(TeamRoom)
    case direct(TeamRoom, TeamDirect)
    case botDirect(TeamRoom, TeamBotDirect)

    var id: String {
        switch self {
        case .bot(let bot): "bot-" + bot.id
        case .team(let room): "team-" + room.room + (room.shownChat.map { "-" + $0.id } ?? "")
        case .direct(let room, let direct): "direct-" + room.room + "-" + direct.member
        case .botDirect(let room, let direct): "bot-direct-" + room.room + "-" + direct.bot
        }
    }

    /// The chat of a team or a direct chat. Nil for a bot.
    var chat: TeamChatKey? {
        switch self {
        case .bot: nil
        case .team(let room): room.chatKey
        case .direct(let room, let direct): TeamChatKey(room: room.room, member: direct.member)
        case .botDirect(let room, let direct): TeamChatKey(room: room.room, bot: direct.bot)
        }
    }

    /// A chat that this person pinned (TeamChatPin): a chat of a team, or a direct chat with a person or an agent. It
    /// shows at the top of the Chats list.
    var isPinnedChat: Bool {
        switch self {
        case .team(let room): room.chatPinned
        case .direct(_, let direct): direct.pinned == true
        case .botDirect(_, let direct): direct.pinned == true
        case .bot: false
        }
    }

    /// The newest activity of a chat of a team: its newest message, or for a team the time when this Mac made or
    /// joined it.
    fileprivate var teamActivity: Date {
        switch self {
        case .bot: .distantPast
        case .team(let room): room.lastActivity
        case .direct(_, let direct): direct.lastMessage?.createdAt?.apiDate ?? .distantPast
        case .botDirect(_, let direct): direct.lastMessage?.createdAt?.apiDate ?? .distantPast
        }
    }
}

enum ChatList {
    /// The teams, their named chats and the direct chats with a person of the rooms (TeamRoom.listedDirects), newest
    /// activity first. A named chat is a row of a team (TeamRoom.inChat). An older service sends no `chats` and no
    /// `directs`, so its rooms bring the teams only.
    static func people(_ rooms: [TeamRoom], local: [TeamChatKey: TeamLastMessage] = [:]) -> [ChatListItem] {
        sorted(peopleItems(rooms, local: local))
    }

    /// The direct chats with a bot of the rooms (TeamRoom.listedBotDirects), newest activity first.
    static func botDirects(_ rooms: [TeamRoom], local: [TeamChatKey: TeamLastMessage] = [:]) -> [ChatListItem] {
        sorted(botDirectItems(rooms, local: local))
    }

    /// The chats of the teams that this person pinned (TeamChatPin), in a fixed order: the teams in the order of the
    /// Mac, and in each team the Team chat, then the named chats in the order of the Mac, then the direct chats with
    /// a person and with an agent by their ID. So a pinned chat keeps its place when a message comes, as a pinned
    /// agent does. These chats are not in the other lists.
    static func pinnedChats(_ rooms: [TeamRoom]) -> [ChatListItem] {
        var chats: [ChatListItem] = []
        for room in rooms {
            chats += ([room] + room.namedChatRooms).filter(\.chatPinned).map(ChatListItem.team)
            let directs = room.directList.filter { $0.pinned == true }.sorted { $0.member < $1.member }
            chats += directs.map { ChatListItem.direct(room, $0) }
            let botDirects = room.botDirectList.filter { $0.pinned == true }.sorted { $0.bot < $1.bot }
            chats += botDirects.map { ChatListItem.botDirect(room, $0) }
        }
        return chats
    }

    /// The Chats list of the iPhone in the sections of Slack (ChatListSection; the person, 2026-11-25: "Sections by
    /// project and personal agents at bottom"): a section for each project, Coconut first and then Gumroad, then the
    /// chats with people, the agents of an earlier release with the chats whose project is gone, then Personal at the
    /// bottom, then Archived. Chats shows them in one level (tree; the person, 2026-12-01: "let's remove the folders it
    /// adds too much hiding"): the title of each section over all its chats, under Working, and Archived as one row
    /// that opens a page (ArchivedChatsRow). The chats that the person pinned, an agent chat (a project or one
    /// of its further chats) and a pinned chat of a team, come first in Pinned, as in the sidebar of Slack, and they
    /// show nowhere else. A project's own chat comes first in its section, as a channel of Slack, and its further chats
    /// follow newest activity first. The chats with people come newest activity first. Above that order a chat with an
    /// unread message comes first in its section (the person, 2026-11-25: "Put unread chats at top"), and Chats moves
    /// the unread chats to Unread under Pinned (tree). An archived chat shows only in
    /// Archived, newest first (the person: "almost everything should be archived / hidden to focus on real work"). A
    /// chat of an archived project that is not archived itself, and a chat that nobody wrote in (AgentChats.isBlank),
    /// show nowhere. A section without rows does not show. `latest` is the date of the newest message of each bot.
    static func sections(bots: [Bot], latest: [String: Date], rooms: [TeamRoom],
                         local: [TeamChatKey: TeamLastMessage] = [:]) -> [ChatListSection] {
        func activity(_ bot: Bot) -> Date { latest[bot.id] ?? bot.createdAt.apiDate ?? .distantPast }
        func newestFirst(_ list: [Bot]) -> [Bot] { list.sorted { (activity($0), $0.id) > (activity($1), $1.id) } }
        let agents = Dictionary(bots.filter { !$0.isChat }.map { ($0.id, $0) }) { first, _ in first }
        // A chat whose project is gone shows as a chat of its own (AgentChats.orphans).
        let orphans = Set(AgentChats.orphans(in: bots).map(\.id))
        let shown = bots.filter { bot in
            (orphans.contains(bot.id) || agents[bot.agentId].map { !$0.archived } == true)
                && AgentChats.isListed(bot, latest: latest)
        }
        // The projects, and the Coconut chat of an older Mac, which sends no `project`.
        let projects = bots.filter { !$0.isChat && !$0.archived && ($0.isProject || $0.coconut) }
            .sorted { (rank($0), $0.createdAt, $0.id) < (rank($1), $1.createdAt, $1.id) }
        func section(of project: Bot) -> ChatListSection? {
            // A chat that the person pinned, the project's own chat or a further one, is in Pinned and nowhere
            // else, as a starred channel of Slack.
            let own = shown.filter { $0.agentId == project.id && !isPinned($0) }
            let items = unreadFirst((own.filter { $0.id == project.id }
                + newestFirst(own.filter { $0.id != project.id })).map(ChatListItem.bot))
            return items.isEmpty ? nil : ChatListSection(kind: .project(project.id), title: project.name, items: items)
        }
        let projectIds = Set(projects.map(\.id))
        // The chats that the person pinned, as the Starred section of Slack: the pinned agent chats, newest activity
        // first, then the pinned chats of the teams in their fixed order.
        let pinned = newestFirst(shown.filter(isPinned)).map(ChatListItem.bot) + pinnedChats(rooms)
        let people = unreadFirst(sorted(peopleItems(rooms, local: local) + botDirectItems(rooms, local: local)))
        let others = unreadFirst(newestFirst(shown.filter { !projectIds.contains($0.agentId) && !isPinned($0) })
            .map(ChatListItem.bot))
        let archived = AgentChats.archived(in: bots, latest: latest)
            .filter { !$0.coconut && !AgentChats.isBlank($0, latest: latest) }.map(ChatListItem.bot)
        var sections: [ChatListSection] = []
        if !pinned.isEmpty { sections.append(ChatListSection(kind: .pinned, title: "Pinned", items: pinned)) }
        sections += projects.filter { !isPersonal($0) }.compactMap(section)
        if !people.isEmpty { sections.append(ChatListSection(kind: .people, title: "Team chats", items: people)) }
        if !others.isEmpty { sections.append(ChatListSection(kind: .others, title: "Other agents", items: others)) }
        sections += projects.filter(isPersonal).compactMap(section)
        if !archived.isEmpty { sections.append(ChatListSection(kind: .archived, title: "Archived", items: archived)) }
        return sections
    }

    /// The place of a project's section: Coconut, then Gumroad, then any other project, in the order of the Mac
    /// (bot_profiles.PROJECTS). Personal has its section at the bottom of the list (isPersonal).
    private static func rank(_ project: Bot) -> Int {
        if project.coconut || project.projectKey == "coconut" { return 0 }
        return project.projectKey == "gumroad" ? 1 : 2
    }

    /// The Personal project, whose section is the last one: the person keeps their own agents under the work. An older
    /// Mac sends no key, so the name tells it then.
    static func isPersonal(_ project: Bot) -> Bool {
        project.projectKey.map { $0 == "personal" } ?? (project.name == "Personal")
    }

    /// The Coconut chat itself, not one of its further chats.
    static func isCoconut(_ bot: Bot) -> Bool { bot.coconut && !bot.isChat }

    /// A chat that the person pinned, at the top of the Chats list in Pinned with the pin mark: a project, one of
    /// its further chats, or an agent of an earlier release (the person: "Don't see a way to pin a chat to the top of
    /// list"). The Coconut chat always shows first in its section and at the top of the Mac sidebar, so it has no pin.
    static func isPinned(_ bot: Bot) -> Bool { bot.pinned && !isCoconut(bot) }

    /// The chat offers Pin or Unpin: both swipes on its row in Chats, its card in the deck, and its menu in the Mac
    /// sidebar. An archived chat shows only in Archived, and Unarchive takes a pinned one back to Pinned.
    static func canPin(_ bot: Bot) -> Bool { !bot.archived && !isCoconut(bot) }

    private static func peopleItems(_ rooms: [TeamRoom], local: [TeamChatKey: TeamLastMessage]) -> [ChatListItem] {
        rooms.flatMap { room in
            ([.team(room)] + room.namedChatRooms.map(ChatListItem.team)).filter { !$0.isPinnedChat }
                + room.listedDirects(local: local).filter { $0.pinned != true }.map { ChatListItem.direct(room, $0) }
        }
    }

    private static func botDirectItems(_ rooms: [TeamRoom], local: [TeamChatKey: TeamLastMessage]) -> [ChatListItem] {
        rooms.flatMap { room in
            room.listedBotDirects(local: local).filter { $0.pinned != true }
                .map { ChatListItem.botDirect(room, $0) }
        }
    }

    private static func sorted(_ items: [ChatListItem]) -> [ChatListItem] {
        items.sorted { ($0.teamActivity, $1.id) > ($1.teamActivity, $0.id) }
    }

    /// The chats of `items` with an unread message, newest activity first, as "Unreads" of Slack: Unread under Pinned
    /// in Chats on the iPhone (unreadSection) and in the Mac sidebar (ChatSections). A muted chat counts no unread
    /// (ChatListItem.unreadCount), so it never shows there. The chat `keeping` (a ChatListItem ID) counts as unread:
    /// the Mac keeps the row of the chat that the person opened from Unread. A stable sort keeps the order of `items`
    /// for chats of the same time.
    static func unread(_ items: [ChatListItem], latest: [String: Date], keeping: String? = nil) -> [ChatListItem] {
        items.enumerated().filter { $0.element.unreadCount > 0 || $0.element.id == keeping }
            .sorted { first, second in
                (first.element.activity(latest: latest), -first.offset)
                    > (second.element.activity(latest: latest), -second.offset)
            }
            .map(\.element)
    }

    /// Unread at the top of Chats on the iPhone, under Working and Pinned (the person, 2026-11-25: "Put unread chats
    /// at top"): the chats with an unread message of every section of `sections` but Pinned and Archived, newest
    /// activity first. A pinned chat stays in Pinned, as in Slack. Chats takes an unread chat out of its own section
    /// (tree). Nil while every chat is read.
    static func unreadSection(_ sections: [ChatListSection], latest: [String: Date]) -> ChatListSection? {
        let listed = sections.filter { $0.kind != .pinned && $0.kind != .archived }
        let items = unread(listed.flatMap(\.items), latest: latest)
        return items.isEmpty ? nil : ChatListSection(kind: .unread, title: "Unread", items: items)
    }

    /// The sections of Chats on the iPhone, one level (HomeLaunchView.chatList). Working comes first (the person,
    /// 2026-12-01: "Working can not be a filter remove that button from there and just make it a section at top"):
    /// every chat of `sections` but the archived ones that `works` (AppStore.chatWorks), in the order of the sections.
    /// Then Pinned, then Unread (unreadSection), as the Mac sidebar has them (ChatSections.make), then the other
    /// sections and Archived. Each chat shows once: a chat leaves Pinned, Unread or its section while it works, and
    /// its section while it is unread, and it comes back when it stops or the person reads it. A section whose chats
    /// all left does not show until then.
    static func tree(_ sections: [ChatListSection], latest: [String: Date],
                     works: (ChatListItem) -> Bool) -> [ChatListSection] {
        let working = sections.filter { $0.kind != .archived }.flatMap(\.items).filter(works)
        var tree = without(Set(working.map(\.id)), in: sections) { $0 == .archived }
        if let unread = unreadSection(tree, latest: latest) {
            tree = without(Set(unread.items.map(\.id)), in: tree) { $0 == .pinned || $0 == .archived }
            tree.insert(unread, at: tree.first?.kind == .pinned ? 1 : 0)
        }
        if !working.isEmpty { tree.insert(ChatListSection(kind: .working, title: "Working", items: working), at: 0) }
        return tree
    }

    /// `sections` without the chats whose IDs are in `moved`, but for the sections whose kind `keeps`. A section that
    /// has no chat left does not show.
    private static func without(_ moved: Set<String>, in sections: [ChatListSection],
                                keeps: (ChatListSection.Kind) -> Bool) -> [ChatListSection] {
        guard !moved.isEmpty else { return sections }
        return sections.compactMap { section in
            guard !keeps(section.kind) else { return section }
            let items = section.items.filter { !moved.contains($0.id) }
            return items.isEmpty ? nil : ChatListSection(kind: section.kind, title: section.title, items: items)
        }
    }

    /// The chats of a section with an unread message first, then the others, each in the order of the section: the
    /// page of a section has its unread chats at the top.
    private static func unreadFirst(_ items: [ChatListItem]) -> [ChatListItem] {
        items.filter { $0.unreadCount > 0 } + items.filter { $0.unreadCount == 0 }
    }
}

/// The sections of the Mac sidebar: the sections of Chats on the iPhone (ChatList.sections), with Unread after Pinned.
/// The person chose on a card to split the sidebar by project as Chats is (2026-11-25): Pinned, Unread, a section for
/// each project, Coconut first, then Team chats, Other agents, Personal at the bottom, and Archived. The Coconut chat has
/// its own row at the top of the sidebar, and Archived has the archived chats of Chats (archived).
struct ChatSections: Equatable {
    /// The chats with an unread message, as "Unreads" of Slack: every chat that is not pinned, the further chats of
    /// the projects too, newest activity first (ChatList.unread). A chat shows here and not in its own section, so it
    /// moves back when the person reads it.
    var unread: [ChatListItem] = []
    /// The pinned agent chats, newest activity first (ChatList.isPinned): a project, or one of its further chats.
    var pinned: [Bot]
    /// The pinned chats of the teams (ChatList.pinnedChats). The section "Pinned" has them after the pinned bots.
    var pinnedChats: [ChatListItem] = []
    /// The sections of the projects, Team chats and Other agents, in the order of Chats on the iPhone, without the
    /// unread chats and the Coconut chat. A section without rows does not show.
    var groups: [ChatListSection] = []
    /// The archived chats and agents, newest activity first: the chats of Archived on the iPhone, so the title here and
    /// the row Archived of Chats count the same chats (ArchivedChatsRow).
    var archived: [Bot] = []

    /// A pinned chat stays in "Pinned", also with an unread message, as in Slack. `bots` are all the bots of the
    /// store, and `latest` is the date of the newest message of each bot (ChatSummaries). The chat `keeping` (a
    /// ChatListItem ID) stays in "Unread" without unread messages: the chat that the person opened from there keeps
    /// its row while it is open, as in Slack, so the read does not move the row away from under the pointer.
    static func make(bots: [Bot], latest: [String: Date], rooms: [TeamRoom],
                     local: [TeamChatKey: TeamLastMessage] = [:], keeping: String? = nil) -> ChatSections {
        let sections = ChatList.sections(bots: bots, latest: latest, rooms: rooms, local: local)
        let pinnedItems = sections.first { $0.kind == .pinned }?.items ?? []
        // The sidebar shows the Coconut chat at its top, and the archived chats in its own Archived.
        let listed = sections.filter { $0.kind != .pinned && $0.kind != .archived }.map { section in
            ChatListSection(kind: section.kind, title: section.title, items: section.items.filter { item in
                if case .bot(let bot) = item { return !ChatList.isCoconut(bot) }
                return true
            })
        }
        func isUnread(_ item: ChatListItem) -> Bool { item.unreadCount > 0 || item.id == keeping }
        let unread = ChatList.unread(listed.flatMap(\.items), latest: latest, keeping: keeping)
        let groups = listed.map { section in
            ChatListSection(kind: section.kind, title: section.title, items: section.items.filter { !isUnread($0) })
        }
        let pinned = pinnedItems.compactMap { item -> Bot? in if case .bot(let bot) = item { bot } else { nil } }
        let archived = (sections.first { $0.kind == .archived }?.items ?? [])
            .compactMap { item -> Bot? in if case .bot(let bot) = item { bot } else { nil } }
        return ChatSections(unread: unread, pinned: pinned,
                            pinnedChats: pinnedItems.filter { if case .bot = $0 { false } else { true } },
                            groups: groups.filter { !$0.items.isEmpty }, archived: archived)
    }
}

/// The To-dos of the agents: the work that each agent tracks (coconut_track_work) and has not finished, so the person
/// sees what the agents work on now and next without another tool. The work that runs comes first, then the work that
/// is stuck or waits, then the work that is ready for review. Each group has its newest item first.
enum AgentTodos {
    static let order = ["working", "blocked", "waiting", "ready"]

    static func make(artifacts: [Artifact], bots: [Bot]) -> [Artifact] {
        let active = Set(bots.filter { !$0.archived }.map(\.id))
        return artifacts
            .filter { $0.kind == "work" && order.contains($0.status) && active.contains($0.botId) }
            .sorted {
                let first = order.firstIndex(of: $0.status) ?? order.count, second = order.firstIndex(of: $1.status) ?? order.count
                return first != second ? first < second : ($0.createdAt, $0.id) > ($1.createdAt, $1.id)
            }
    }

    /// The word for the state of a To-do. "waiting" is the agent that waits, not a card for the person.
    static func label(_ status: String) -> String {
        switch status {
        case "working": "Working"
        case "blocked": "Blocked"
        case "waiting": "Waiting"
        case "ready": "Ready for review"
        default: StatusLabel.label(for: status)
        }
    }

    /// The symbol of a To-do: a dot that fills while the agent works on it.
    static func symbol(_ status: String) -> String {
        switch status {
        case "working": "circle.dotted.circle"
        case "blocked": "exclamationmark.circle"
        case "waiting": "clock"
        case "ready": "checkmark.circle"
        default: "circle"
        }
    }
}

extension ChatListItem {
    /// The newest activity of the chat. `latest` is the date of the newest message of each bot (ChatSummaries).
    /// Home sorts its unread chats by it.
    func activity(latest: [String: Date]) -> Date {
        if case .bot(let bot) = self { return latest[bot.id] ?? bot.createdAt.apiDate ?? .distantPast }
        return teamActivity
    }

    /// The unread messages of the chat. A muted chat counts none, so it never moves to "Unreads".
    var unreadCount: Int {
        switch self {
        case .bot(let bot): BotChatMute.unread(bot)
        case .team(let room): room.shownChatMuted ? 0 : room.unread ?? 0
        case .direct(_, let direct): direct.unread ?? 0
        case .botDirect(_, let direct): direct.unread ?? 0
        }
    }
}

/// The face of a team, or of a person without a face of its own: letters on a fill of `BoardStyle.faceColors`.
enum LetterFace {
    /// The first letters of the first two words, or the first letters of a name of one word, in uppercase. Nil for a
    /// name without a letter: the face then shows its symbol.
    static func letters(_ name: String, count: Int = 2) -> String? {
        let words = name.split { !$0.isLetter && !$0.isNumber }.filter { $0.contains(where: \.isLetter) }
        guard let first = words.first else { return nil }
        if count > 1, words.count > 1, let a = first.first(where: \.isLetter), let b = words[1].first(where: \.isLetter) {
            return String([a, b]).uppercased()
        }
        return String(first.filter(\.isLetter).prefix(count)).uppercased()
    }

    /// The face of the writer of a message without a face of its own: the first letter of the name that the message
    /// has, on the fill of the member ID of the message. Both come from the message, not from the member list, so a
    /// message looks the same before and after its writer leaves the team. Only a writer whose name the Mac never
    /// learned ("Former member") has no letter: the neutral face.
    static func person(memberId: String, name: String?) -> (letters: String?, colorIndex: Int) {
        (name.flatMap { letters($0, count: 1) }, colorIndex(memberId))
    }

    /// The fill for an ID: the same ID always gets the same fill, also after a new name.
    static func colorIndex(_ id: String) -> Int {
        Int(characterSeed(id) % UInt64(BoardStyle.faceColors.count))
    }
}

extension TeamRoom {
    /// Who is in the chat: "3 people", or "3 people, 1 bot" when the team has a bot that a teammate can ask. Nil while
    /// the list has no member.
    var whoLine: String? {
        guard !memberList.isEmpty else { return nil }
        let count = people.count
        let line = count == 1 ? "1 person" : "\(count) people"
        let bots = TeamMentions.bots(of: self).count
        guard bots > 0 else { return line }
        return line + (bots == 1 ? ", 1 agent" : ", \(bots) agents")
    }
}

/// One row of the `@` list of the team chat: a bot that a teammate can ask, another person of the team, or everyone.
/// Its `id` is the ID that a send puts into `mentions`: the `t-` ID of the bot, or the member ID of the person. A send
/// puts the member ID of each other person in the place of `everyone` (TeamMentions.expanded).
enum TeamMentionTarget: MentionableBot, Equatable, Sendable {
    case bot(TeamRoomBot)
    case person(TeamMember)
    /// `@everyone`: each other person of the team, as Slack's @channel. No agent.
    case everyone

    static let everyoneId = "everyone"

    var id: String {
        switch self {
        case .bot(let bot): bot.id
        case .person(let member): member.member
        case .everyone: Self.everyoneId
        }
    }

    var name: String {
        switch self {
        case .bot(let bot): bot.name
        case .person(let member): member.name
        case .everyone: "everyone"
        }
    }

    var isMentionable: Bool { true }

    var mentionedPerson: TeamMember? { if case .person(let member) = self { member } else { nil } }

    var rowIdentifier: String {
        switch self {
        case .bot(let bot): "mention-bot-\(bot.id)"
        case .person(let member): "mention-person-\(member.member)"
        case .everyone: "mention-everyone"
        }
    }
}

/// The names of team bots and people in the team chat: a bot with `@`, a person with `@` or by the name alone
/// (BotMentions.namedPeople). A mention of a bot asks the bot. A mention of a person starts no turn: it tells the
/// person, also in a quiet team.
enum TeamMentions {
    /// The most mentions that the Mac takes in one message (`MAX_MENTIONS` in backend/coconut/team_store.py). A send
    /// with more saves nothing, so a message that the Mac refuses for its mentions never waits for a retry.
    static let limit = 16
    static let overLimit = "Name at most \(limit) people and agents in one message."

    /// The rows of the `@` list: the bots that a teammate can ask, then the people of the team, each group in the order
    /// of the names, then `everyone`. This is the one place of that rule. A person is each member that is not a Mac for
    /// a team only and is not this person. An older service does not notify a named person in a quiet team, so its list
    /// has the bots only (TeamRoom.knowsPersonMentions). `everyone` needs one other person at least, and at most
    /// `limit` of them.
    static func targets(of room: TeamRoom) -> [TeamMentionTarget] {
        let people = others(in: room)
        let everyone: [TeamMentionTarget] = (1...limit).contains(people.count) ? [.everyone] : []
        return byName(bots(of: room).map(TeamMentionTarget.bot)) + byName(people.map(TeamMentionTarget.person)) + everyone
    }

    /// The people that the `@` list offers: each person of the team but this one, on a service that knows a mention of
    /// a person.
    private static func others(in room: TeamRoom) -> [TeamMember] {
        room.knowsPersonMentions ? room.people.filter { $0.thisMac != true } : []
    }

    /// The `mentions` of a send: each ID once, with the member ID of each other person in the place of `everyone`. The
    /// Mac and the log see only the people, so each Mac notifies its person as for a mention by name, and an older app
    /// reads the message as it reads any other.
    static func expanded(_ ids: [String], in room: TeamRoom) -> [String] {
        var seen = Set<String>()
        return ids.flatMap { $0 == TeamMentionTarget.everyoneId ? others(in: room).map(\.member) : [$0] }
            .filter { seen.insert($0).inserted }
    }

    private static func byName(_ items: [TeamMentionTarget]) -> [TeamMentionTarget] {
        items.sorted {
            switch $0.name.localizedStandardCompare($1.name) {
            case .orderedAscending: true
            case .orderedDescending: false
            case .orderedSame: $0.id < $1.id
            }
        }
    }

    /// True when the `mentions` of a send fit the limit. The Mac counts each item of the list, so this does too.
    static func fits(_ mentions: [String]) -> Bool {
        mentions.count <= limit
    }

    /// The bots that a teammate can ask: the bots of the team that answer each member (`open`). A bot of a person,
    /// also of this person, answers no teammate: it is only the author of the pages that the person shares. This is
    /// the one place of that rule. The `@` list, the line of who is in the chat and the section "Agents" of the Team
    /// screen (TeamBotSection) read it.
    static func bots(of room: TeamRoom) -> [TeamRoomBot] {
        var seen = Set<String>()
        return room.botList.filter { $0.isOpen && seen.insert($0.id).inserted }
    }
}

/// One row of the `#` list of a team chat: the Team chat of the team, by the name of the team, or a named chat.
struct TeamChatMention: MentionableBot, Equatable, Sendable {
    /// The chat that the link of the name opens.
    let key: TeamChatKey
    let name: String

    var id: String { key.chat ?? "" }
    var isMentionable: Bool { true }
    var listedName: String { "#" + name }
    var rowIdentifier: String { "mention-chat-" + (key.chat ?? "team") }
    func spokenName(among rows: [TeamChatMention]) -> String { name + ", chat" }
}

/// Names of chats in a team chat, as Slack links its channels: `#` and the name of a chat of the team
/// (docs/team-log.md, "Names of chats"). The `#` list of the composer writes them. The message keeps the plain text,
/// so the Mac, the log and an older app see no change. A bubble shows each such name as a link that opens the chat.
/// The person asked for it (skills/coconut/references/app-changes.md): keep it.
enum TeamChatLinks {
    /// The rows of the `#` list: the Team chat by the name of the team, then the named chats in the order of the names.
    static func chats(of room: TeamRoom) -> [TeamChatMention] {
        let named = room.namedChats.filter { !$0.name.isEmpty }
            .sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
            .map { TeamChatMention(key: TeamChatKey(room: room.room, chat: $0.id), name: $0.name) }
        let team = room.name.isEmpty ? [] : [TeamChatMention(key: TeamChatKey(room: room.room), name: room.name)]
        return team + named
    }

    /// The address of a chat, as the widgets write it (HomeScreenLink.team): `coconut://open/team/<room>?chat=<ID>`.
    static func url(of key: TeamChatKey) -> URL? {
        var parts = URLComponents()
        parts.scheme = "coconut"
        parts.host = "open"
        parts.path = "/team/" + key.room
        parts.queryItems = key.chat.map { [URLQueryItem(name: "chat", value: $0)] }
        return parts.url
    }

    /// The chat of such an address: the Team chat or a named chat. Nil for any other address, also for a direct chat.
    static func chat(of url: URL) -> TeamChatKey? {
        guard url.scheme?.lowercased() == "coconut", url.host()?.lowercased() == "open" else { return nil }
        let path = url.pathComponents.filter { $0 != "/" }
        guard path.count == 2, path[0] == "team" else { return nil }
        let query = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []
        func value(_ name: String) -> String? { query.first { $0.name == name }?.value.flatMap { $0.isEmpty ? nil : $0 } }
        guard value("member") == nil, value("bot") == nil else { return nil }
        return TeamChatKey(room: path[1], chat: value("chat"))
    }

    /// The text of a bubble with each `#` name of a chat of the team as a Markdown link: the longest name that follows
    /// `#`, in any case, as a word of its own. A name inside a link stays as it is, and so does a text with a code mark
    /// (`), as TeamMentionEmphasis does.
    static func text(_ text: String, room: TeamRoom) -> String {
        guard text.contains("#"), !text.contains("`") else { return text }
        let rows = Self.chats(of: room).sorted { $0.name.count > $1.name.count }
        let links = text.ranges(of: #/\[[^\]]*\]\([^)]*\)/#)
        var result = ""
        var rest = text.startIndex
        var index = text.startIndex
        while index < text.endIndex, let hash = text[index...].firstIndex(of: "#") {
            index = text.index(after: hash)
            guard startsName(hash, in: text), !links.contains(where: { $0.contains(hash) }) else { continue }
            for row in rows {
                guard let nameEnd = Self.end(of: row.name, after: hash, in: text), let link = Self.url(of: row.key)
                else { continue }
                let shown = text[hash..<nameEnd].replacingOccurrences(of: "\\", with: "\\\\")
                    .replacingOccurrences(of: "[", with: "\\[").replacingOccurrences(of: "]", with: "\\]")
                result += String(text[rest..<hash]) + "[" + shown + "](" + link.absoluteString + ")"
                rest = nameEnd
                index = nameEnd
                break
            }
        }
        return result + String(text[rest...])
    }

    /// A `#` where a word starts.
    private static func startsName(_ hash: String.Index, in text: String) -> Bool {
        guard hash > text.startIndex else { return true }
        let before = text[text.index(before: hash)]
        return before.isWhitespace || "([{\"'“‘*".contains(before)
    }

    /// The end of `name` right after `hash`, when the name ends there as a word: grace.com and #Notices2 name no chat
    /// Notices.
    private static func end(of name: String, after hash: String.Index, in text: String) -> String.Index? {
        guard let range = text.range(of: name, options: [.anchored, .caseInsensitive, .diacriticInsensitive],
                                     range: text.index(after: hash)..<text.endIndex) else { return nil }
        guard range.upperBound < text.endIndex else { return range.upperBound }
        let after = text[range.upperBound]
        if after == "." {
            let next = text.index(after: range.upperBound)
            guard next < text.endIndex else { return range.upperBound }
            return text[next].isLetter || text[next].isNumber || "_-".contains(text[next]) ? nil : range.upperBound
        }
        return after.isWhitespace || ",!?;:)]}\"'”’*…—–".contains(after) ? range.upperBound : nil
    }
}

/// How a bubble shows a message that names this person: the name of the person in bold, with its `@` or without it,
/// as Markdown already shows a strong word. No new color. A bubble shows each other name as the text has it.
enum TeamMentionEmphasis {
    /// What VoiceOver adds to such a bubble, as the bold name shows it.
    static let spoken = "Names you"

    /// True when the message of another writer names this person in its `mentions`.
    static func namesMe(_ message: TeamMessage?, room: TeamRoom) -> Bool {
        guard let message, !message.isOwn, let own = room.ownMember else { return false }
        return message.mentions?.contains(own.member) == true
    }

    /// The text of the bubble: each name of this person in bold, with its `@` or without it, as the composer of the
    /// writer finds a name (BotMentions.namedPeople): the whole name, and its first word when no other person and no
    /// agent of the team has that word. A text with a code mark (`) stays as it is, because a mark of Markdown inside
    /// code would show as a character.
    static func text(_ text: String, message: TeamMessage?, room: TeamRoom) -> String {
        guard namesMe(message, room: room), let own = room.ownMember, !own.name.isEmpty, !text.contains("`")
        else { return text }
        // `@everyone` names this person too, but `everyone` alone is a plain word.
        let everyone = BotMentions.nameRanges(of: ["everyone"], in: text).filter { _, range in
            range.lowerBound > text.startIndex && text[text.index(before: range.lowerBound)] == "@"
        }
        let names = BotMentions.nameRanges(of: forms(of: own, in: room), in: text)
        let ranges = (names + everyone.filter { found in !names.contains { $0.range.overlaps(found.range) } })
            .sorted { $0.range.lowerBound < $1.range.lowerBound }
        var result = ""
        var rest = text.startIndex
        for (_, range) in ranges {
            var start = range.lowerBound
            if start > text.startIndex, text[text.index(before: start)] == "@" { start = text.index(before: start) }
            guard start >= rest else { continue }
            result += String(text[rest..<start]) + "**" + String(text[start..<range.upperBound]) + "**"
            rest = range.upperBound
        }
        return result + String(text[rest...])
    }

    /// The forms of the name of this person that name the person.
    private static func forms(of own: TeamMember, in room: TeamRoom) -> [String] {
        func first(_ name: String) -> String {
            String(name.split(whereSeparator: \.isWhitespace).first ?? "").lowercased()
        }
        let whole = own.name.trimmingCharacters(in: .whitespacesAndNewlines)
        let word = String(whole.split(whereSeparator: \.isWhitespace).first ?? "")
        let taken = Set(room.people.filter { $0.member != own.member }.map { first($0.name) }
                        + TeamMentions.bots(of: room).map { $0.name.lowercased() })
        guard word != whole, word.count >= 3, !taken.contains(word.lowercased()) else { return [whole] }
        return [whole, word]
    }
}

extension TeamRoom {
    /// The row of the team shows the round "@" mark: an unread message names this person. An older service sends no
    /// `mentioned`, so its row shows no mark.
    var showsMentionMark: Bool { mentioned == true }
}

/// What VoiceOver reads for the row of a team or of a named chat in the Chats list and in the Mac sidebar.
enum TeamRowSpeech {
    static let named = "You are named"

    /// The name (for a named chat: the name of the chat and of the team), the newest message, the unread count,
    /// "You are named" while the row shows the mark, "Muted" for a muted chat and "Pinned" for a pinned chat.
    static func label(_ room: TeamRoom, preview: String?) -> String {
        let unread = room.unread ?? 0
        return [room.shownChat.map { $0.name + ", " + room.name } ?? room.name, preview,
                unread > 0 ? UnreadBadge.spoken(unread) : nil,
                room.showsMentionMark ? named : nil,
                room.shownChatMuted ? TeamChatMute.spoken : nil,
                room.chatPinned ? TeamChatPin.spoken : nil].compactMap { $0 }.joined(separator: ", ")
    }
}

/// The footer of the switch "Notifications" on the Team screen. Off still notifies for a mention of this person, but
/// only a service that knows a mention of a person does so (TeamRoom.knowsPersonMentions).
enum TeamNotificationFooter {
    static let on = "Get notified when someone writes in this team."
    static let off = "You get a notification only when someone names you."
    static let onWithMuted = on + " A muted chat notifies only when someone names you."

    /// With the switch on, a team with a muted chat (TeamChatMute) gets the longer text.
    static func text(enabled: Bool, room: TeamRoom) -> String {
        if enabled { return room.namedChats.contains(where: TeamChatMute.showsMark) ? onWithMuted : on }
        return room.knowsPersonMentions ? off : on
    }
}

/// One row of the section "Agents" of the Team screen.
enum TeamBotRow: Identifiable, Equatable, Sendable {
    /// A bot that a teammate can ask (TeamMentions.bots).
    case answers(TeamRoomBot)
    /// A bot of a Mac for a team only that does not answer in the chat. It only publishes pages.
    case pagesOnly(TeamRoomBot)
    /// A Mac for a team only that has no bot in the team.
    case noBot(TeamMember)

    /// Also the accessibility identifier of the row.
    var id: String {
        switch self {
        case .answers(let bot), .pagesOnly(let bot): "team-bot-" + bot.id
        case .noBot(let mac): "team-mac-" + mac.member
        }
    }

    var name: String {
        switch self {
        case .answers(let bot), .pagesOnly(let bot): bot.name
        case .noBot(let mac): mac.name
        }
    }

    /// The member ID of the Mac for a team only of the row. A removal of the row removes that Mac (TeamRemoval).
    var member: String? {
        switch self {
        case .answers(let bot), .pagesOnly(let bot): bot.member
        case .noBot(let mac): mac.member
        }
    }

    /// The bot of the row, for its face. A Mac without a bot shows a quiet symbol of a Mac instead.
    var bot: TeamRoomBot? {
        switch self {
        case .answers(let bot), .pagesOnly(let bot): bot
        case .noBot: nil
        }
    }

    /// The quiet text at the right end of the row.
    var note: String? {
        switch self {
        case .answers: nil
        case .pagesOnly: "Pages only"
        case .noBot: "No agent yet"
        }
    }

    /// What VoiceOver reads for the row: one sentence.
    var spoken: String {
        switch self {
        case .answers: name + ", agent"
        case .pagesOnly: name + ", agent, pages only"
        case .noBot: name + ", no agent yet"
        }
    }
}

/// The section "Agents" of the Team screen: what the Macs for a team only bring to the team. A bot of a person is only
/// the author of the pages that the person shares, so it never shows. A Mac for a team only is no person, so the
/// section "Members" does not show it (TeamRoom.people), and this section does.
enum TeamBotSection {
    static let askLine = "Type @ in the team chat to ask an agent."

    /// The bots that a teammate can ask, the other bots of the Macs for a team only, and one row for each such Mac
    /// without a bot, in the order of their names. An older service sends no `open` and no `bot_only`, so the
    /// section then has no row, as before.
    static func rows(of room: TeamRoom) -> [TeamBotRow] {
        let macs = room.memberList.filter(\.isBotOnly)
        let macIds = Set(macs.map(\.member))
        let withBot = Set(room.botList.compactMap(\.member))
        let answers = TeamMentions.bots(of: room)
        var seen = Set(answers.map(\.id))
        let pagesOnly = room.botList.filter { bot in
            bot.member.map(macIds.contains) == true && seen.insert(bot.id).inserted
        }
        let rows = answers.map(TeamBotRow.answers) + pagesOnly.map(TeamBotRow.pagesOnly)
            + macs.filter { !withBot.contains($0.member) }.map(TeamBotRow.noBot)
        return rows.sorted {
            switch $0.name.localizedStandardCompare($1.name) {
            case .orderedAscending: true
            case .orderedDescending: false
            case .orderedSame: $0.id < $1.id
            }
        }
    }

    /// The bot whose direct chat the row opens: a bot that answers in the chat, and that this person can send a direct
    /// message to now (TeamRoom.directBot). Nil for each other row, which keeps its plain form.
    static func directBot(of row: TeamBotRow, in room: TeamRoom) -> TeamRoomBot? {
        guard case .answers(let bot) = row else { return nil }
        return room.directBot(bot.id)
    }

    /// The line under the section: only while a row is a bot that a teammate can ask.
    static func footer(for rows: [TeamBotRow]) -> String? {
        rows.contains { if case .answers = $0 { true } else { false } } ? askLine : nil
    }
}

/// The line under the name in an empty team chat.
enum TeamChatEmptyLine {
    /// One sentence, and a second one when the team has a bot that the person can ask (TeamMentions.bots). A direct
    /// chat has one sentence about its person.
    static func text(for room: TeamRoom, peer: TeamDirectPeer? = nil) -> String {
        if let peer { return "Messages here go only to \(peer.name)." }
        let line = "Messages here go to each person in \(room.name)."
        return TeamMentions.bots(of: room).isEmpty ? line : line + " Type @ to ask an agent."
    }
}
