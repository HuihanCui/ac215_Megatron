import Foundation
import XCTest
@testable import HealthOpsCore

private final class TimingProtocol: URLProtocol, @unchecked Sendable {
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(#"{"status":"needs_clarification","explanation_status":"not_applicable","answer":"Choose dates","timing":{"request_id":"synthetic","total_ms":42,"spans":[{"stage":"router","duration_ms":35,"outcome":"ok","model":"test-model","prompt_tokens":100,"completion_tokens":10,"load_ms":2,"prompt_eval_ms":20,"generation_ms":10}]}}"#.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}

final class RequestTimingTests: XCTestCase {
    func testClientMeasuresRequestAndDecodesSharedServerStages() async throws {
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [TimingProtocol.self]
        let session = URLSession(configuration: config)
        defer { session.invalidateAndCancel() }
        let client = APIClient(baseURL: URL(string: "https://fixture.example.test")!, token: "synthetic", session: session)
        let result = try await client.ask(AskRequest(question: "Synthetic question", timezone: "UTC", provider: nil))
        XCTAssertEqual(result.timing?.requestID, "synthetic")
        XCTAssertEqual(result.timing?.spans.first?.loadMS, 2)
        XCTAssertEqual(result.timing?.spans.first?.promptTokens, 100)
        XCTAssertGreaterThanOrEqual(try XCTUnwrap(result.clientDurationMS), 0)
        XCTAssertEqual(result.status, .needsClarification)
    }

    func testVLLMMetricsDecodeWithoutOllamaDurations() throws {
        let data = Data(#"{"stage":"writer","duration_ms":150,"outcome":"ok","time_to_first_token_ms":40,"queue_ms":2,"generation_ms":90,"mean_itl_ms":10}"#.utf8)
        let span = try JSONDecoder().decode(TimingSpan.self, from: data)
        XCTAssertEqual(span.timeToFirstTokenMS, 40)
        XCTAssertEqual(span.queueMS, 2)
        XCTAssertEqual(span.meanITLMS, 10)
        XCTAssertNil(span.loadMS)
        XCTAssertNil(span.promptEvalMS)
    }

    func testOldServerWithoutTimingStillDecodes() throws {
        let data = Data(#"{"status":"answered","explanation_status":"verified","answer":"Synthetic answer"}"#.utf8)
        let result = try JSONDecoder().decode(AskResponse.self, from: data)
        XCTAssertNil(result.timing)
        XCTAssertNil(result.clientDurationMS)
        XCTAssertEqual(result.answer, "Synthetic answer")
    }
}
