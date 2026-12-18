import FreefallCore
import Testing
@testable import FreefallClient

/// No audio device. A stopped player can still call back for discarded buffers.
@Suite struct LivePlaybackDiagnosticsTests {
    @Test func interruptionInvalidatesOnlyEarlierBuffers() throws {
        let log = LivePlaybackDiagnostics()
        #expect(log.snapshot == nil)
        log.begin()
        log.receive(bytes: 1_920, dropped: false)
        let old = try #require(log.scheduled())
        log.flush(.interrupted)
        log.receive(bytes: 3_840, dropped: false)
        let next = try #require(log.scheduled())
        log.playedBack(old)
        #expect(log.snapshot?.playedBack == 0)
        log.playedBack(next)
        let counts = try #require(log.snapshot)
        #expect(counts.received == 2 && counts.bytes == 5_760)
        #expect(counts.scheduled == 2 && counts.playedBack == 1)
        #expect(counts.flushes == [.interrupted: 1])
    }

    @Test func stopAndItsAcknowledgementLeaveOneFrozenSnapshot() throws {
        let log = LivePlaybackDiagnostics()
        log.begin()
        log.receive(bytes: 48, dropped: false)
        let old = try #require(log.scheduled())
        log.flush(.stopped)
        log.flush(.ended)
        log.receive(bytes: 48, dropped: true)
        #expect(log.snapshot?.flushes == [.stopped: 1])
        #expect(log.snapshot?.received == 1)
        log.begin()
        log.playedBack(old)
        #expect(log.snapshot == DiagnosticReport.LivePlayback())
    }

    @Test func distinguishDroppedBuffersFromAnIdleEngineOrPlayer() throws {
        let log = LivePlaybackDiagnostics()
        log.begin()
        log.receive(bytes: 100, dropped: true)
        log.receive(bytes: 100, dropped: false)
        log.drop(startFailed: true)
        log.receive(bytes: 100, dropped: false)
        _ = log.scheduled(engineRunning: false, nodePlaying: true)
        log.receive(bytes: 100, dropped: false)
        _ = log.scheduled(engineRunning: true, nodePlaying: false)
        let counts = try #require(log.snapshot)
        #expect(counts.received == 4 && counts.scheduled == 2)
        #expect(counts.dropped == 2 && counts.startFailures == 1)
        #expect(counts.engineStopped == 1 && counts.nodeStopped == 1)
    }
}
