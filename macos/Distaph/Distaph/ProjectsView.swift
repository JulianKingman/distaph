// Projects: what footage is from or about. They nest like folders.

import SwiftUI

struct ProjectsView: View {
    @Environment(AppModel.self) private var model
    @State private var selected: String?
    @State private var creatingUnder: String?? = nil  // .some(nil) = at the top
    @State private var newTitle = ""

    var body: some View {
        HSplitView {
            List(selection: $selected) {
                ForEach(model.projects) { p in
                    HStack {
                        Image(systemName: "folder")
                        Text(p.title)
                        Spacer()
                        Text("\(p.clipsIncludingChildren)").foregroundStyle(.secondary).monospacedDigit()
                    }
                    .padding(.leading, CGFloat(p.depth) * 16)
                    .tag(p.slug)
                    .contextMenu {
                        Button("New Project Inside…") { creatingUnder = .some(p.slug) }
                        Button("Show Clips") { showClips(p.slug) }
                    }
                }
            }
            .safeAreaInset(edge: .bottom) {
                Button { creatingUnder = .some(nil) } label: { Label("New Project", systemImage: "plus") }
                    .buttonStyle(.borderless).padding(8).frame(maxWidth: .infinity, alignment: .leading)
            }
            // After the inset: its full-width button would undo the limit.
            .frame(minWidth: 260, idealWidth: 300, maxWidth: 420)
            Group {
                if let selected, let p = model.projects.first(where: { $0.slug == selected }) {
                    ProjectDetail(project: p, showClips: { showClips(p.slug) }, deleted: { self.selected = nil })
                        .id(p.slug)
                } else {
                    ContentUnavailableView("Choose a project", systemImage: "folder",
                                           description: Text("Projects are what your footage is from or about. A clip can be in several."))
                }
            }
            .frame(minWidth: 420, maxWidth: .infinity, maxHeight: .infinity)
        }
        .navigationTitle("Projects")
        .alert(alertTitle,
               isPresented: Binding(get: { creatingUnder != nil }, set: { if !$0 { creatingUnder = nil } })) {
            TextField("Title", text: $newTitle)
            Button("Create") { Task { await create() } }
            Button("Cancel", role: .cancel) { newTitle = "" }
        }
    }

    private var alertTitle: String {
        if case .some(.some(let parent)) = creatingUnder { return "New project inside \(model.projectTitle(parent))" }
        return "New project"
    }

    private func showClips(_ slug: String) {
        model.libraryProjectFilter = slug
        model.section = .library
    }

    private func create() async {
        let t = newTitle.trimmingCharacters(in: .whitespaces)
        newTitle = ""
        let parent = creatingUnder ?? nil
        creatingUnder = nil
        guard !t.isEmpty else { return }
        var args: [String: Any] = ["title": t]
        if let parent { args["parent"] = parent }
        if let r = await model.perform("projects.create", args, as: CreatedProject.self) { selected = r.slug }
    }
}

struct ProjectDetail: View {
    @Environment(AppModel.self) private var model
    let project: Project
    let showClips: () -> Void
    let deleted: () -> Void
    @State private var title = ""
    @State private var notes = ""
    @State private var parent: String?
    @State private var confirmDelete = false

    var body: some View {
        Form {
            Section {
                TextField("Title", text: $title).onSubmit { Task { await rename() } }
                Picker("Inside", selection: $parent) {
                    Text("Nothing (top level)").tag(String?.none)
                    ForEach(model.projects.filter { $0.slug != project.slug && !$0.slug.hasPrefix(project.slug + "/") }) { p in
                        Text(String(repeating: "   ", count: p.depth) + p.title).tag(Optional(p.slug))
                    }
                }
                .onChange(of: parent) { _, new in
                    if new != project.parent { Task { await move(to: new) } }
                }
                LabeledContent("Clips", value: project.clips == project.clipsIncludingChildren
                               ? "\(project.clips)"
                               : "\(project.clips) here, \(project.clipsIncludingChildren) including projects inside")
            }
            Section("Notes") {
                TextEditor(text: $notes).frame(minHeight: 120).font(.body)
                HStack {
                    Text("Notes help the local model and Claude suggest the right project.").font(.caption).foregroundStyle(.secondary)
                    Spacer()
                    Button("Save Notes") { Task { await saveNotes() } }.disabled(notes == (project.notes ?? ""))
                }
            }
            Section {
                HStack {
                    Button("Show Clips", action: showClips)
                    Spacer()
                    Button("Delete Project…", role: .destructive) { confirmDelete = true }
                        .disabled(project.clipsIncludingChildren > 0 || model.projects.contains { $0.parent == project.slug })
                        .help("Only an empty project with nothing inside it can be deleted.")
                }
            }
        }
        .formStyle(.grouped)
        .onAppear { title = project.title; notes = project.notes ?? ""; parent = project.parent }
        .confirmationDialog("Delete “\(project.title)”?", isPresented: $confirmDelete) {
            Button("Delete", role: .destructive) {
                Task { if await model.perform("projects.delete", ["slug": project.slug], as: Nothing.self) != nil { deleted() } }
            }
        }
    }

    private func rename() async {
        let t = title.trimmingCharacters(in: .whitespaces)
        guard !t.isEmpty, t != project.title else { return }
        await model.perform("projects.rename", ["slug": project.slug, "title": t], as: Nothing.self)
    }

    private func saveNotes() async {
        await model.perform("projects.set_notes", ["slug": project.slug, "notes": notes], as: Nothing.self)
    }

    private func move(to newParent: String?) async {
        var args: [String: Any] = ["slug": project.slug]
        if let newParent { args["parent"] = newParent }
        await model.perform("projects.move", args, as: String.self)
    }
}
