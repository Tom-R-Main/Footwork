// Development-only, local Apple Silicon host. Run inside one private disposable boot directory.
import Darwin
import Foundation
import Virtualization

private enum BootError: Error {
    case unsupported, wrongDirectory, badImage, duplicateLog, bootFailed
}

private final class Observer: NSObject, VZVirtualMachineDelegate {
    func guestDidStop(_ virtualMachine: VZVirtualMachine) {
        print("guest_stopped")
        exit(0)
    }

    func virtualMachine(_ virtualMachine: VZVirtualMachine, didStopWithError error: Error) {
        print("guest_failed")
        exit(1)
    }
}

@main
private enum Boot {
    static func trusted(_ name: String, directory: Bool = false) throws -> URL {
        var info = stat()
        guard lstat(name, &info) == 0, info.st_uid == getuid(),
              info.st_mode & 0o777 == (directory ? 0o700 : 0o600),
              info.st_mode & S_IFMT == (directory ? S_IFDIR : S_IFREG),
              directory || (info.st_size > 0 && info.st_nlink == 1)
        else { throw BootError.badImage }
        return URL(fileURLWithPath: name)
    }

    @MainActor static func launch() throws {
        guard VZVirtualMachine.isSupported else { throw BootError.unsupported }
        let battery = CommandLine.arguments.dropFirst() == ["--battery"]
        let worker = battery || CommandLine.arguments.dropFirst() == ["--worker"]
        guard getuid() != 0, worker || CommandLine.arguments.dropFirst() == ["--disposable"] else {
            throw BootError.wrongDirectory
        }
        _ = try trusted(".", directory: true)
        let loader = VZLinuxBootLoader(kernelURL: try trusted("Image"))
        let offline = " fb_tunnels=none bonding.max_bonds=0 dummy.numdummies=0 sch_teql.max_equalizers=0"
        loader.commandLine = [
            "console=hvc0", "root=/dev/vda", "rootfstype=ext4", "rootwait", "rw",
            "quiet", "loglevel=3", "systemd.show_status=no", "systemd.getty_auto=no",
            "systemd.unit=footwork-check.target", "panic=0",
        ].joined(separator: " ") + (battery ? offline : "")
        let configuration = VZVirtualMachineConfiguration()
        configuration.bootLoader = loader
        configuration.cpuCount = 2
        configuration.memorySize = 4 * 1024 * 1024 * 1024
        configuration.entropyDevices = [VZVirtioEntropyDeviceConfiguration()]
        let disk = try VZDiskImageStorageDeviceAttachment(url: trusted("guest.raw"), readOnly: false)
        let source = try VZDiskImageStorageDeviceAttachment(url: trusted("source.raw"), readOnly: true)
        configuration.storageDevices = [
            VZVirtioBlockDeviceConfiguration(attachment: disk),
            VZVirtioBlockDeviceConfiguration(attachment: source),
        ]
        let graphics = VZVirtioGraphicsDeviceConfiguration()
        graphics.scanouts = [VZVirtioGraphicsScanoutConfiguration(widthInPixels: 1600, heightInPixels: 1000)]
        configuration.graphicsDevices = [graphics]
        configuration.networkDevices = []
        configuration.directorySharingDevices = []
        if worker {
            // Create only a new child of the validated, private boot directory.
            guard mkdir("exchange", 0o700) == 0 else { throw BootError.wrongDirectory }
            let shared = try trusted("exchange", directory: true)
            let share = VZVirtioFileSystemDeviceConfiguration(tag: "fw_exchange")
            share.share = VZSingleDirectoryShare(directory: VZSharedDirectory(url: shared, readOnly: false))
            configuration.directorySharingDevices = [share]
        }
        configuration.socketDevices = []
        let output = open("serial.log", O_CREAT | O_WRONLY | O_EXCL | O_NOFOLLOW, 0o600)
        guard output >= 0 else { throw BootError.duplicateLog }
        let serial = VZVirtioConsoleDeviceSerialPortConfiguration()
        serial.attachment = VZFileHandleSerialPortAttachment(
            fileHandleForReading: nil,
            fileHandleForWriting: FileHandle(fileDescriptor: output, closeOnDealloc: true))
        configuration.serialPorts = [serial]
        try configuration.validate()
        let observer = Observer()
        let vm = VZVirtualMachine(configuration: configuration)
        vm.delegate = observer
        vm.start { result in
            if case .failure = result {
                print("start_failed")
                exit(1)
            }
            print("guest_started")
            fflush(stdout)
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 570) {
            vm.stop { _ in exit(124) }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 595) { exit(124) }
        withExtendedLifetime((observer, vm)) { RunLoop.main.run() }
        throw BootError.bootFailed
    }

    @MainActor static func main() {
        do { try launch() }
        catch {
            print("boot_refused", (error as NSError).code)
            exit(1)
        }
    }
}
