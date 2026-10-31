import Foundation
import HealthOpsCore
import SwiftUI

/// Phone chat state. Clarification replies carry a server-issued continuation.
/// Reset on server, token, account or provider changes to discard stale replies.
@MainActor
final class AssistantModel: ObservableObject {
    enum ProviderChoice: String, CaseIterable, Identifiable {
        case healthkit
        case googleHealth = "google_health"
        case all
        var id: String { rawValue }
        var label: String { self == .all ? "All channels" : ProviderLabel.display(rawValue) }
        /// The request value: nil means every channel.
        var requestValue: String? { self == .all ? nil : rawValue }
    }

    @Published private(set) var conversation = AssistantConversation()
    @Published var questionDraft = ""
    @Published var provider: ProviderChoice = .all {
        didSet { if oldValue != provider { reset(reason: "data source changed") } }
    }
    @Published private(set) var busy = false
    @Published private(set) var notice: String?

    private var task: Task<Void, Never>?

    var turns: [AssistantConversation.Turn] { conversation.turns }

    /// Drops the history and invalidates in-flight work. Called by AppModel on scope changes.
    func reset(reason: String) {
        task?.cancel()
        task = nil
        conversation.reset()
        busy = false
        notice = "History cleared (\(reason)). Pending server clarification state expires within one hour."
    }

    func ask(serverURL: URL, token: String) {
        let question = questionDraft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !question.isEmpty, !busy else { return }
        questionDraft = ""
        notice = nil
        let ticket = conversation.begin(question: question, provider: provider.requestValue)
        let request = AskRequest(
            question: question, timezone: TimeZone.current.identifier, provider: provider.requestValue,
            conversationID: conversation.conversationID,
            conversationVersion: conversation.conversationVersion)
        let client = APIClient(baseURL: serverURL, token: token)
        busy = true
        task = Task { [weak self] in
            let outcome: AssistantConversation.Outcome
            do {
                outcome = .response(try await client.ask(request))
            } catch let failure as ServiceFailure {
                outcome = .failure(failure)
            } catch {
                outcome = .failure(.unavailable((error as NSError).localizedDescription))
            }
            await MainActor.run {
                guard let self else { return }
                // A response for a previous generation (server, token or account changed) is
                // dropped here; `complete` refuses it.
                if !self.conversation.complete(ticket, with: outcome) {
                    self.notice = "Ignored a late response that belonged to a previous server, token or account."
                }
                if self.conversation.inFlight == nil { self.busy = false }
                self.task = nil
            }
        }
    }

    func cancel() {
        task?.cancel()
    }
}
