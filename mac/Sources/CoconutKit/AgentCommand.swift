import Foundation

/// `coconut agent`: the agents of this Mac, and Delete and Restore as the Exact app does them.
///
/// The service does the work (backend/coconut/bot_profiles.py, agent_tool) on the main listener, with the token of
/// `<data>/gateway/bridge.json`, as for `coconut team` (BridgeTransport). A delete archives the agent: its folder, its
/// chats and its pages stay, its routines stop, and its work waits until a restore.
public enum AgentCommand: Equatable, Sendable {
    case list(json: Bool)
    case delete(String, confirm: String?, json: Bool)
    case restore(String, json: Bool)

    public static let usage = "This is not a form of coconut agent. Run coconut help agent."

    /// Read the arguments after `agent`.
    public static func parse(_ arguments: [String]) throws -> AgentCommand {
        var positional: [String] = []
        var confirm: String?
        var json = false
        var index = 0
        while index < arguments.count {
            let argument = arguments[index]
            index += 1
            if argument == "--json" && !json {
                json = true
            } else if argument == "--confirm" && confirm == nil && index < arguments.count {
                confirm = arguments[index]
                index += 1
            } else if argument.hasPrefix("--confirm=") && confirm == nil {
                confirm = String(argument.dropFirst("--confirm=".count))
            } else if argument.hasPrefix("-") {
                throw TeamFailure(lines: [usage], status: 64)
            } else {
                positional.append(argument)
            }
        }
        switch (positional.first, positional.count) {
        case (nil, _) where confirm == nil: return .list(json: json)
        case ("delete"?, 2): return .delete(positional[1], confirm: confirm, json: json)
        case ("restore"?, 2) where confirm == nil: return .restore(positional[1], json: json)
        default: throw TeamFailure(lines: [usage], status: 64)
        }
    }
}

/// One agent of `GET /v1/agents`.
public struct AgentRecord: Codable, Equatable, Sendable {
    public var id: String
    public var name: String
    public var folder: String?
    /// "active" or "deleted".
    public var state: String
    /// The reason why the agent stays, for the Coconut agent and the projects, else nil.
    public var stays: String?
    /// The routines that a delete stops.
    public var routines: [String]
    /// The work that waits until a restore.
    public var waiting: [String]

    /// Each key always, also `stays` as null, so a reader of --json finds the same keys each time.
    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(id, forKey: .id)
        try container.encode(name, forKey: .name)
        try container.encode(folder, forKey: .folder)
        try container.encode(state, forKey: .state)
        try container.encode(stays, forKey: .stays)
        try container.encode(routines, forKey: .routines)
        try container.encode(waiting, forKey: .waiting)
    }
}

public struct AgentTool: Sendable {
    let transport: TeamTransport

    public init(transport: TeamTransport) {
        self.transport = transport
    }

    public func run(_ command: AgentCommand) async -> TeamOutput {
        do {
            switch command {
            case .list(let json):
                let agents = try await list()
                if json { return TeamOutput(lines: [try Self.json(["agents": agents])]) }
                if agents.isEmpty { return TeamOutput(lines: ["This Mac has no agents."]) }
                return TeamOutput(lines: agents.enumerated().flatMap { number, agent in
                    (number > 0 ? [""] : []) + ["Agent: \(agent.name)", "ID: \(agent.id)", "State: \(agent.state)",
                                                "Folder: \(agent.folder ?? "none")"]
                })
            case .delete(let argument, let confirm, let json):
                return try await delete(argument, confirm: confirm, json: json)
            case .restore(let argument, let json):
                return try await restore(argument, json: json)
            }
        } catch let failure as TeamFailure {
            return TeamOutput(lines: failure.lines, status: failure.status)
        } catch {
            return TeamOutput(lines: ["The Coconut service gave an answer that this tool cannot read. Run coconut update, "
                                      + "then try again."], status: 1)
        }
    }

    func delete(_ argument: String, confirm: String?, json: Bool) async throws -> TeamOutput {
        let agents = try await list()
        let agent = try find(argument, in: agents, verb: "coconut agent delete")
        if let stays = agent.stays { throw TeamFailure("\(stays) Nothing changed.") }
        let word = target(agent, in: agents)
        let command = "coconut agent delete \(word) --confirm \(TeamTool.shellWord(agent.name))"
        if agent.state == "deleted" {
            return json ? TeamOutput(lines: [try Self.json(Result(agent: agent, changed: false))])
                : TeamOutput(lines: ["The agent \(agent.name) is deleted already. Nothing changed."])
        }
        guard let confirm else {
            if json { return TeamOutput(lines: [try Self.json(Result(agent: agent, changed: false, command: command))]) }
            return TeamOutput(lines: [
                "This deletes the agent \(agent.name) (ID \(agent.id)), as Delete in the Coconut app does.",
                "Folder: \(agent.folder ?? "none"). The folder, the chats and the pages stay.",
                "Routines that stop: " + (agent.routines.isEmpty ? "none" : agent.routines.joined(separator: "; ")),
                "Work that waits until a restore: " + (agent.waiting.isEmpty ? "none" : agent.waiting.joined(separator: "; ")),
                "Restore in the app, or with coconut agent restore \(word).",
                "No person can confirm here, so the command needs the name of the agent. To delete it, run:",
                command,
            ])
        }
        guard confirm == agent.name else {
            throw TeamFailure(lines: ["The name after --confirm is not the name of the agent \(agent.name). Nothing changed.",
                                      "To delete it, run:", command])
        }
        let after = try await change(agent, archived: true)
        if json { return TeamOutput(lines: [try Self.json(Result(agent: after, changed: true))]) }
        return TeamOutput(lines: ["The agent \(agent.name) is deleted.",
                                  "Restore it in the app, or with coconut agent restore \(word)."])
    }

    func restore(_ argument: String, json: Bool) async throws -> TeamOutput {
        let agents = try await list()
        let agent = try find(argument, in: agents, verb: "coconut agent restore")
        guard agent.state == "deleted" else {
            return json ? TeamOutput(lines: [try Self.json(Result(agent: agent, changed: false))])
                : TeamOutput(lines: ["The agent \(agent.name) is not deleted. Nothing changed."])
        }
        let after = try await change(agent, archived: false)
        if json { return TeamOutput(lines: [try Self.json(Result(agent: after, changed: true))]) }
        return TeamOutput(lines: ["The agent \(agent.name) is restored. Its routines and its waiting work go on."])
    }

    // Steps

    struct Result: Encodable {
        var agent: AgentRecord
        var changed: Bool
        var command: String?
    }

    struct Agents: Decodable {
        var agents: [AgentRecord]
    }

    struct Changed: Decodable {
        var agent: AgentRecord
    }

    func list() async throws -> [AgentRecord] {
        try JSONDecoder().decode(Agents.self, from: try await call("GET", "/v1/agents")).agents
    }

    /// Archive the agent, or bring it back, then check the state that the service gives back.
    func change(_ agent: AgentRecord, archived: Bool) async throws -> AgentRecord {
        let after = try JSONDecoder().decode(Changed.self, from: try await call(
            "PATCH", "/v1/agents/\(TeamTool(transport: transport).path(agent.id))", ["archived": archived])).agent
        guard after.state == (archived ? "deleted" : "active") else {
            throw TeamFailure("The service answered, but the agent \(agent.name) is still \(after.state). Run coconut "
                              + "agent, then try again.")
        }
        return after
    }

    /// The agent with this ID, else the one agent with this name (case does not matter). Several agents can have one
    /// name, for example a deleted one and a new one: the tool does not guess, it asks for the ID.
    func find(_ argument: String, in agents: [AgentRecord], verb: String) throws -> AgentRecord {
        if let agent = agents.first(where: { $0.id == argument }) { return agent }
        let named = agents.filter { $0.name.caseInsensitiveCompare(argument) == .orderedSame }
        if named.count == 1 { return named[0] }
        guard named.isEmpty else {
            throw TeamFailure(lines: ["More than one agent of this Mac has the name \(TeamTool.shellWord(argument)). "
                                      + "Nothing changed. Give the ID in place of the name: \(verb) <ID>"]
                              + named.map { "Agent: \($0.name) (ID \($0.id), \($0.state))" })
        }
        throw TeamFailure("No agent of this Mac has the name or ID \(TeamTool.shellWord(argument)). Run coconut agent to "
                          + "see them.")
    }

    /// The word that names the agent in a command: its name, or its ID when another agent has the same name.
    func target(_ agent: AgentRecord, in agents: [AgentRecord]) -> String {
        agents.filter { $0.name.caseInsensitiveCompare(agent.name) == .orderedSame }.count > 1 ? agent.id
            : TeamTool.shellWord(agent.name)
    }

    func call(_ method: String, _ path: String, _ body: [String: Any]? = nil) async throws -> Data {
        do {
            return try await TeamTool(transport: transport).call(method, path, body)
        } catch let failure as TeamFailure where failure == .oldService {
            throw TeamFailure("The Coconut service on this Mac does not take agent commands. Run coconut update, then "
                              + "coconut status, then try again.")
        }
    }

    static func json<Value: Encodable>(_ value: Value) throws -> String {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        return String(decoding: try encoder.encode(value), as: UTF8.self)
    }
}
