import Foundation
import XCTest
@testable import HealthOpsCore

final class ClarificationTests: XCTestCase {
    static let json = #"{"status":"needs_clarification","explanation_status":"not_applicable","answer":"Which scope?","conversation_id":"synthetic-session","conversation_version":2,"conversation_expires_at":"2026-11-01T20:00:00.123456+00:00","clarification":{"version":1,"fields":[{"id":"metrics","label":"Metrics?","selection":"multiple","allows_custom":true,"options":[{"id":"steps","label":"Steps","reply_text":"steps"},{"id":"sleep","label":"Sleep duration","reply_text":"sleep_duration"}]},{"id":"time_range","label":"When?","selection":"single","allows_custom":true,"options":[{"id":"seven","label":"7 days","reply_text":"past 7 days"},{"id":"thirty","label":"30 days","reply_text":"past 30 days"}]}]}}"#

    func testSelectionsAreExplicitAndCustomCorrectionIsPreserved() throws {
        let response = try JSONDecoder().decode(AskResponse.self, from: Data(Self.json.utf8))
        let form = try XCTUnwrap(response.clarification)
        var draft = ClarificationDraft()
        XCTAssertEqual(draft.reply(for: form), "")
        let metric = form.fields[0], time = form.fields[1]
        draft.toggle(metric.options[0], in: metric)
        draft.toggle(metric.options[1], in: metric)
        draft.toggle(time.options[0], in: time)
        draft.toggle(time.options[1], in: time)
        draft.custom = "Actually steps only"
        XCTAssertEqual(draft.reply(for: form), "steps, sleep_duration; past 30 days; Additional details or correction: Actually steps only")
        XCTAssertFalse(draft.reply(for: form).contains("past 7 days"))
    }

    func testCheckpointRestoresOnlyMatchingUnexpiredScopeAndContainsNoEvidence() throws {
        let response = try JSONDecoder().decode(AskResponse.self, from: Data(Self.json.utf8))
        let saved = try XCTUnwrap(PendingClarification(scope: "synthetic-scope", question: "recently?", response: response))
        let before = saved.expiresAt.addingTimeInterval(-60)
        XCTAssertNotNil(saved.response(for: "synthetic-scope", now: before))
        XCTAssertNil(saved.response(for: "another-account", now: before))
        XCTAssertNil(saved.response(for: "synthetic-scope", now: saved.expiresAt))
        let restored = try JSONDecoder().decode(PendingClarification.self, from: JSONEncoder().encode(saved))
        XCTAssertEqual(restored, saved)
        let text = String(decoding: saved.responseData, as: UTF8.self)
        XCTAssertFalse(text.contains("cards"))
        XCTAssertFalse(text.contains("model_text"))
    }
}
