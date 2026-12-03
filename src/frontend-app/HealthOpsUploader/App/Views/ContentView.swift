import HealthOpsCore
import SwiftUI

enum AppTab: String, CaseIterable {
    case overview, ask, journal, setup

    var title: String {
        switch self {
        case .overview: "Overview"
        case .ask: "Ask Your Assistant"
        case .journal: "Workouts & Meals"
        case .setup: "Setup"
        }
    }

    var icon: String {
        switch self {
        case .overview: "chart.xyaxis.line"
        case .ask: "bubble.left.and.bubble.right"
        case .journal: "figure.strengthtraining.traditional"
        case .setup: "gearshape"
        }
    }
}

struct ContentView: View {
    @EnvironmentObject private var model: AppModel
    @State private var selectedTab: AppTab = .overview

    var body: some View {
        VStack(spacing: 0) {
            ZStack {
                workspace
                    .opacity(selectedTab == .setup ? 0 : 1)
                    .allowsHitTesting(selectedTab != .setup)
                    .accessibilityHidden(selectedTab == .setup)
                if selectedTab == .setup { SetupView() }
            }
            Divider()
            HStack(alignment: .top, spacing: 0) {
                ForEach(AppTab.allCases, id: \.self) { tab in
                    let selected = selectedTab == tab
                    Button {
                        if selectedTab != tab {
                            UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder),
                                                            to: nil, from: nil, for: nil)
                            selectedTab = tab
                        }
                    } label: {
                        VStack(spacing: 3) {
                            Image(systemName: tab.icon)
                                .font(.body.weight(.semibold))
                                .frame(width: 52, height: 28)
                                .background(selected ? Color.accentColor.opacity(0.15) : .clear, in: Capsule())
                            Text(tab.title)
                                .font(.caption2.weight(selected ? .bold : .medium))
                                .multilineTextAlignment(.center)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .frame(maxWidth: .infinity, minHeight: 48, alignment: .top)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(selected ? Color.accentColor : .secondary)
                    .accessibilityLabel(tab.title)
                    .accessibilityAddTraits(selected ? .isSelected : [])
                    .accessibilityIdentifier("tab-" + tab.rawValue)
                }
            }
            .padding(.top, 5)
            .padding(.horizontal, 4)
            .background(.bar)
        }
        .task {
            if model.hasToken && model.user == nil { await model.connect() }
        }
    }

    @ViewBuilder private var workspace: some View {
        if let identity = model.identity.current {
            WorkspaceView(model: model, account: identity, selectedTab: $selectedTab)
                .id(identity.credentialVersion.description + identity.serverURL.absoluteString + identity.user.id)
        } else if model.hasToken {
            ContentUnavailableView {
                Label("Connect your account", systemImage: "person.crop.circle")
            } actions: {
                Button("Open setup") { selectedTab = .setup }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else {
            WorkspaceView(model: model, account: nil, selectedTab: $selectedTab)
        }
    }
}

/// Server, account, Health access, upload consent and sync. Numbered as the onboarding order.
struct SetupView: View {
    @State private var deviceView: DeviceView?
    private enum DeviceView: String, Identifiable {
        case charts, chat
        var id: Self { self }
    }
    @EnvironmentObject private var model: AppModel

    var body: some View {
        NavigationStack {
            Form {
                serverSection
                if model.hasToken {
                    Section("On-device views") {
                        Button("Device charts") { deviceView = .charts }
                        Button("Device chat history") { deviceView = .chat }
                    }
                }
                healthKitSection
                consentSection
                syncSection
                GoogleHealthSection(google: model.googleHealth)
                #if DEBUG
                debugSection
                #endif
                logSection
            }
            .navigationTitle("Setup")
            .sheet(item: $deviceView) { view in
                VStack {
                    HStack { Spacer(); Button("Done") { deviceView = nil } }.padding(.horizontal)
                    if view == .charts {
                        HomeView(home: model.home, openSetup: { deviceView = nil })
                    } else {
                        ChatView(assistant: model.assistant)
                    }
                }
                .padding(.top)
            }
        }
    }

    private var serverSection: some View {
        Section("1. Server and account") {
            TextField("Server URL", text: $model.serverURLText)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .keyboardType(.URL)
            SecureField("Account token (stored for this server)", text: $model.tokenDraft)
            HStack {
                Button("Save token") { model.saveToken() }
                    .disabled(model.tokenDraft.isEmpty)
                Spacer()
                Text(model.hasToken ? "Token present" : "No token").foregroundStyle(.secondary)
            }
            Button("Connect and verify identity") { Task { await model.connect() } }
                .disabled(!model.hasToken || model.serverURL == nil)
            if let user = model.user {
                LabeledContent("Server user", value: "\(user.displayName) · \(user.id.prefix(8))…")
                LabeledContent("Data environment", value: user.dataMode ?? "Unknown — uploads blocked")
            }
        }
    }

    private var healthKitSection: some View {
        Section("2. Apple Health read access (on this phone)") {
            Button("Request Apple Health authorization") {
                Task { await model.requestHealthKitAuthorization() }
            }
            .disabled(!model.healthDataAvailable)
            LabeledContent("Status", value: model.healthKitRequested
                ? "Sheet completed this session. Change choices in Settings › Health › Data Access & Devices."
                : (model.healthDataAvailable ? "Not requested in this session" : "Apple Health unavailable on this device"))
                .font(.footnote)
            Text("Reading on the phone is separate from uploading. Grant consent in step 3, then explicitly sync in step 4.")
                .font(.footnote).foregroundStyle(.secondary)
        }
    }

    private var consentSection: some View {
        Section("3. Upload consent (sending data to the server)") {
            if model.consentCoversCurrentScope, let consent = model.consent {
                LabeledContent("Granted", value: consent.grantedAt.formatted(date: .abbreviated, time: .shortened))
                LabeledContent("History from", value: consent.historyStart.formatted(date: .abbreviated, time: .omitted))
                Text(consent.enabledMetrics.map(\.rawValue).sorted().joined(separator: ", "))
                    .font(.footnote).foregroundStyle(.secondary)
                Button("Revoke consent", role: .destructive) { model.revokeConsent() }
            } else {
                ConsentForm()
            }
        }
    }

    private var syncSection: some View {
        Section("4. Sync") {
            Button(model.syncing ? "Syncing…" : "Sync now") { model.sync() }
                .disabled(model.syncing || !model.consentCoversCurrentScope)
            if model.syncing {
                Button("Cancel sync", role: .destructive) { model.cancelSync(reason: "requested") }
            }
            ForEach(SyncedType.allCases, id: \.self) { type in
                if let state = model.states[type] {
                    SyncRow(type: type, state: state)
                }
            }
            Text("Each page is stored before upload and its anchor commits only after the server confirms it. Deleted Apple Health samples are counted here but not removed from the server.")
                .font(.footnote).foregroundStyle(.secondary)
        }
    }

    #if DEBUG
    private var debugSection: some View {
        Section("Debug (not in release builds)") {
            #if targetEnvironment(simulator)
            Button("Write synthetic samples into the Simulator") {
                Task { await model.seedSyntheticSamples() }
            }
            #endif
            Button("Reset anchors to demonstrate replay") { model.resetAnchorsForReplayDemo() }
                .disabled(model.user == nil)
        }
    }
    #endif

    private var logSection: some View {
        Section("Activity") {
            ForEach(model.messages, id: \.self) { line in
                Text(line).font(.caption.monospaced())
            }
        }
    }
}

struct SyncRow: View {
    let type: SyncedType
    let state: SyncState

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack {
                Text(type.metric.rawValue).font(.subheadline.bold())
                Spacer()
                Text(state.pending == nil ? "committed" : "pending page kept")
                    .font(.caption)
                    .foregroundStyle(state.pending == nil ? Color.green : Color.orange)
            }
            Text("inserted \(state.totalInserted) · duplicates \(state.totalDuplicates) · deleted upstream, not synced: \(state.unsyncedDeletedCount)")
                .font(.caption).foregroundStyle(.secondary)
            if !state.unmappable.isEmpty {
                Text("not uploaded, could not be mapped: \(state.unmappable.count) (recorded)")
                    .font(.caption).foregroundStyle(.orange)
            }
        }
    }
}

struct ConsentForm: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        if model.user == nil {
            Text("Connect first: consent is bound to the verified server user.")
                .font(.footnote).foregroundStyle(.secondary)
        } else if let rejection = model.uploadRejection {
            Text(rejection).font(.footnote).foregroundStyle(.red)
        } else {
            Text("Uploads raw Apple Health samples (value, unit, start/end time, source and device labels, sample UUID) to the server above, under the connected account. No display strings, no other Health data.")
                .font(.footnote)
            Text("Start with steps from yesterday. Review the destination and selected fields before widening the history range.")
                .font(.footnote).foregroundStyle(.secondary)
            DatePicker("Upload history from", selection: $model.historyStart, in: ...Date(), displayedComponents: .date)
            ForEach(Metric.allCases.filter { metric in SyncedType.allCases.contains { $0.metric == metric } }, id: \.self) { metric in
                Toggle(metric.rawValue, isOn: Binding(
                    get: { model.selectedMetrics.contains(metric) },
                    set: { on in
                        if on { model.selectedMetrics.insert(metric) } else { model.selectedMetrics.remove(metric) }
                    }))
            }
            Button("I agree to upload the selected data") { model.grantConsent() }
                .disabled(model.selectedMetrics.isEmpty)
        }
    }
}

/// Server-side Google Health (Fitbit) connection. Data synced here is stored on the server
/// under the connected account, like HealthKit uploads; the phone never holds Google tokens.
struct GoogleHealthSection: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject var google: GoogleHealthModel
    @State private var confirmDelete = false
    @State private var syncDays = 30

    var body: some View {
        Section("5. Google Health (Fitbit) via the server") {
            if model.user == nil {
                Text("Connect and verify identity first; the Google authorization is bound to the server account.")
                    .font(.footnote).foregroundStyle(.secondary)
            } else if let status = google.status, !status.configured {
                Text("This server has no Google Health connector configured.").font(.footnote).foregroundStyle(.secondary)
            } else if let status = google.status, status.connected {
                LabeledContent("Status", value: status.linkedAccount == true ? "Connected, Google Health account linked" : "Connected")
                if let last = status.lastSyncAt { LabeledContent("Last sync", value: String(last.prefix(16)).replacingOccurrences(of: "T", with: " ")) }
                Stepper("Sync the last \(syncDays) days", value: $syncDays, in: 1...90)
                Button(google.busy ? "Working…" : "Sync Google Health now") { withClient { google.sync(client: $0, days: syncDays) } }
                    .disabled(google.busy)
                Text("Fitbit steps, resting heart rate, HRV (RMSSD) and sleep for the chosen days are copied from Google Health to the server and stored under this account. Apple Health copies inside Google Health are skipped; continuous heart rate is not synced from this channel.")
                    .font(.footnote).foregroundStyle(.secondary)
                if let report = google.lastReport { ConnectorSyncReportView(report: report) }
                Button("Disconnect Google Health", role: .destructive) { withClient { google.disconnect(client: $0) } }
                    .disabled(google.busy)
                Button("Delete synced Google Health data from the server", role: .destructive) { confirmDelete = true }
                    .disabled(google.busy)
                    .confirmationDialog("Delete every Google Health record stored for this account?", isPresented: $confirmDelete, titleVisibility: .visible) {
                        Button("Delete records", role: .destructive) { withClient { google.deleteSyncedData(client: $0) } }
                    }
            } else {
                Button(google.busy ? "Waiting for authorization…" : "Connect Google Health") { withClient { google.connect(client: $0) } }
                    .disabled(google.busy)
                Text("Opens Google's authorization page in a browser sheet. Use the Google Account linked to your Fitbit; the server stores an encrypted refresh token and the phone never sees it.")
                    .font(.footnote).foregroundStyle(.secondary)
                if let outcome = google.status?.lastSessionOutcome, outcome != "connected" {
                    Text(ConnectionOutcome.describe(outcome)).font(.footnote).foregroundStyle(.orange)
                }
            }
            if let message = google.message {
                Text(message).font(.footnote)
            }
        }
        .onAppear { withClient { google.refresh(client: $0) } }
        .onChange(of: model.user?.id) { _, _ in withClient { google.refresh(client: $0) } }
    }

    private func withClient(_ action: (APIClient) -> Void) {
        guard model.user != nil, let client = model.currentClient() else { return }
        action(client)
    }
}

struct ConnectorSyncReportView: View {
    let report: ConnectorSyncReport

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text("Last sync \(report.windowStart) to \(report.windowEnd)").font(.caption.bold())
            ForEach(report.types, id: \.dataType) { item in
                HStack {
                    Text(item.dataType).font(.caption.monospaced())
                    Spacer()
                    Text(Self.summary(item))
                        .font(.caption2)
                        .foregroundStyle(Self.tone(item))
                }
            }
        }
    }

    static func summary(_ item: ConnectorSyncReport.TypeReport) -> String {
        if let error = item.error { return error }
        var text = "new \(item.inserted) · same \(item.duplicates)"
        if !item.conflicts.isEmpty { text += " · revised upstream \(item.conflicts.count)" }
        if item.skippedOtherPlatform > 0 { text += " · skipped \(item.skippedOtherPlatform) non-Fitbit" }
        if !item.warnings.isEmpty { text += " · " + item.warnings.joined(separator: "; ") }
        return text
    }

    static func tone(_ item: ConnectorSyncReport.TypeReport) -> Color {
        if item.error != nil { return .red }
        return item.conflicts.isEmpty ? .secondary : .orange
    }
}
