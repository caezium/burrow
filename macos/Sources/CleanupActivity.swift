import Darwin
import Foundation

/// Trash is a separate removal path. Check the tree before opening the reviewed
/// item ourselves, or our own pinned descriptor would make every item look busy.
struct CleanupActivity {
    private struct FileID: Hashable {
        let device: UInt64
        let inode: UInt64
    }

    private struct Snapshot {
        var open = Set<FileID>()
        var owners = Set<String>()
        var rust = false

        mutating func record(_ name: String) {
            owners.insert(name.components(separatedBy: " helper")[0])
            if ["cargo", "rustc", "rustdoc", "rustup", "rustfmt", "clippy-driver",
                "rust-analyzer", "rls", "rust-gdb", "rust-gdbgui", "rust-lldb"].contains(name)
                || name.hasPrefix("cargo-") || name.hasPrefix("rustup-") {
                rust = true
            }
        }

        mutating func record(_ info: vinfo_stat) {
            open.insert(FileID(device: UInt64(info.vst_dev), inode: info.vst_ino))
        }

        func allows(_ path: String, _ files: [FileID]) -> Bool {
            open.isDisjoint(with: files) && CleanupActivity.ownerIdle(path, owners: owners, rust: rust)
        }
    }

    // The broad scan includes mapped files. It can veto a move, but only a
    // fresh native probe can authorize one after the preceding rename.
    private lazy var baseline = Self.capture()

    mutating func isIdle(_ path: String) -> Bool {
        guard let files = Self.identities(path), let baseline, baseline.allows(path, files),
              let current = Self.live() else { return false }
        return current.allows(path, files)
    }

    private static func live() -> Snapshot? {
        // libproc may lose a process or descriptor mid-scan. Some system
        // processes and guarded descriptors are outside our visibility.
        func goneOrHidden() -> Bool {
            errno == ESRCH || errno == EBADF || errno == EPERM || errno == EACCES
        }

        var pids = [pid_t](repeating: 0, count: 8192)
        var fds = [proc_fdinfo](repeating: proc_fdinfo(), count: 65536)
        var name = [CChar](repeating: 0, count: 256)
        let capacity = Int32(fds.count * MemoryLayout<proc_fdinfo>.stride)
        let count = proc_listallpids(&pids, Int32(pids.count * MemoryLayout<pid_t>.stride))
        guard count > 0, count < pids.count else { return nil }
        var snapshot = Snapshot()
        var sawSelf = false
        var cwd = proc_vnodepathinfo()
        var info = vnode_fdinfo()
        for pid in pids.prefix(Int(count)) where pid > 0 {
            let bytes = proc_pidinfo(pid, PROC_PIDLISTFDS, 0, &fds, capacity)
            if bytes <= 0 && goneOrHidden() { continue }
            guard bytes >= 0, bytes < capacity, Int(bytes) % MemoryLayout<proc_fdinfo>.stride == 0 else { return nil }
            let length = proc_name(pid, &name, UInt32(name.count))
            if length <= 0 && goneOrHidden() { continue }
            guard length > 0, length < name.count else { return nil }
            name[Int(length)] = 0
            snapshot.record(String(cString: name).lowercased())
            let size = Int32(MemoryLayout<proc_vnodepathinfo>.stride)
            let got = proc_pidinfo(pid, PROC_PIDVNODEPATHINFO, 0, &cwd, size)
            if got <= 0 && goneOrHidden() { continue }
            guard got == size else { return nil }
            snapshot.record(cwd.pvi_cdir.vip_vi.vi_stat)
            for fd in fds.prefix(Int(bytes) / MemoryLayout<proc_fdinfo>.stride)
            where fd.proc_fdtype == UInt32(PROX_FDTYPE_VNODE) {
                let size = Int32(MemoryLayout<vnode_fdinfo>.stride)
                let got = proc_pidfdinfo(pid, fd.proc_fd, PROC_PIDFDVNODEINFO, &info, size)
                if got <= 0 && goneOrHidden() { continue }
                guard got == size else { return nil }
                snapshot.record(info.pvi.vi_stat)
            }
            sawSelf = sawSelf || pid == getpid()
        }
        return sawSelf ? snapshot : nil
    }

    static func ownerIdle(_ path: String, owners: Set<String>, rust: Bool) -> Bool {
        let parts = (path as NSString).pathComponents
        for (parent, component) in zip(parts, parts.dropFirst()) {
            let parent = parent.lowercased()
            let name = component.lowercased()
            if rust && (name == ".cargo" || name == ".rustup") { return false }
            if (parent == "application support" || parent == "caches" ||
                (parent == ".cache" && name == "electron")) && owners.contains(name) {
                return false
            }
        }
        return true
    }

    private static func capture() -> Snapshot? {
        guard let result = try? MoleProcess.capture(executable: "/usr/sbin/lsof",
            args: ["-nP", "+c", "0", "-F0pcfDi"], timeout: 5),
              result.exitCode == 0, !result.timedOut,
              result.stdout.hasSuffix("\0\n") else { return nil }
        var snapshot = Snapshot()
        var sawSelf = false
        for line in result.stdout.split(separator: "\n") {
            let fields = line.split(separator: "\0")
            guard let tag = fields.first else { return nil }
            if tag.first == "p" {
                guard let pid = Int32(tag.dropFirst()),
                      let command = fields.first(where: { $0.first == "c" }) else { return nil }
                sawSelf = sawSelf || pid == getpid()
                snapshot.record(command.dropFirst().lowercased())
            } else if tag.first == "f" {
                // Sockets and pipes have no device/inode pair. A filesystem socket
                // is deferred during the physical walk, including a relative bind.
                guard let device = fields.first(where: { $0.hasPrefix("D0x") }),
                      let inode = fields.first(where: { $0.first == "i" }) else { continue }
                guard let dev = UInt64(device.dropFirst(3), radix: 16),
                      let ino = UInt64(inode.dropFirst()) else { return nil }
                snapshot.open.insert(FileID(device: dev, inode: ino))
            } else {
                return nil
            }
        }
        return sawSelf && !snapshot.open.isEmpty ? snapshot : nil
    }

    private static func identities(_ path: String) -> [FileID]? {
        guard let root = strdup(path) else { return nil }
        defer { free(root) }
        var paths: [UnsafeMutablePointer<CChar>?] = [root, nil]
        guard let tree = fts_open(&paths, FTS_PHYSICAL | FTS_NOCHDIR | FTS_XDEV, nil) else { return nil }
        defer { fts_close(tree) }
        var files = [FileID]()
        while true {
            errno = 0
            guard let entry = fts_read(tree)?.pointee else { return errno == 0 ? files : nil }
            switch Int32(entry.fts_info) {
            case FTS_DP, FTS_SL, FTS_SLNONE: continue
            case FTS_D, FTS_F: break
            default: return nil
            }
            guard let info = entry.fts_statp?.pointee else { return nil }
            let id = FileID(device: UInt64(UInt32(bitPattern: info.st_dev)), inode: info.st_ino)
            if let first = files.first, first.device != id.device { return nil }
            files.append(id)
        }
    }
}
