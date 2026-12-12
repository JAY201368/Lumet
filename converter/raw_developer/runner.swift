// Research-only: run the installed, unmodified Metal kernels on supplied research buffers.
// Manifest specifies kernel, buffer files, output size, and number of pixels.
import Foundation
import Metal

struct Job: Decodable {
    let name: String
    let kernel: String
    let buffers: [String]
    let output: String
    let outputBufferIndex: Int?
    let outputBytes: Int
    let pixels: Int
    let gridWidth: Int?
    let gridHeight: Int?
}
let root = URL(fileURLWithPath: CommandLine.arguments[2])
let jobs = try JSONDecoder().decode([Job].self, from: Data(contentsOf: root.appendingPathComponent("jobs.json")))
guard let device = MTLCreateSystemDefaultDevice(), let queue = device.makeCommandQueue() else {
    fatalError("Metal unavailable")
}
// '-' permits source-only runs without loading any manufacturer executable.
let library: MTLLibrary? = CommandLine.arguments[1] == "-" ? nil : try device.makeLibrary(URL: URL(fileURLWithPath: CommandLine.arguments[1]))
let referenceLibrary: MTLLibrary?
if CommandLine.arguments.count > 3 {
    let source = try String(contentsOfFile: CommandLine.arguments[3], encoding: .utf8)
    let options = MTLCompileOptions()
    options.fastMathEnabled = true
    referenceLibrary = try device.makeLibrary(source: source, options: options)
} else {
    referenceLibrary = nil
}
// Keep generated buffers through their final consumer and write the terminal output.
let pruneIntermediates = CommandLine.arguments.dropFirst(4).contains("--prune-intermediates")
let finalOutput = jobs.last?.output
let generatedNames = Set(jobs.map { $0.output })
// Compute the last reader before assigning slots. ChromaFinish needs both the
// unfiltered and filtered image. A simple alternating pair would alias them.
var lastReader: [String: Int] = [:]
var slots: [String: Int] = [:]
var availableAfter: [Int] = []
var capacity: [Int] = []
var storage: [Int: MTLBuffer] = [:]
if pruneIntermediates {
    for (i, job) in jobs.enumerated() {
        for name in job.buffers where generatedNames.contains(name) { lastReader[name] = i }
    }
    for (i, job) in jobs.enumerated() {
        let slot = availableAfter.firstIndex { $0 < i } ?? capacity.count
        if slot == capacity.count { capacity.append(0); availableAfter.append(0) }
        availableAfter[slot] = lastReader[job.output] ?? i
        capacity[slot] = max(capacity[slot], job.outputBytes)
        slots[job.output] = slot
    }
}
var pipelines: [String: MTLComputePipelineState] = [:]
for job in jobs {
    if pipelines[job.kernel] == nil {
        guard let function = (job.kernel.hasPrefix("recovered") ? referenceLibrary : library)?.makeFunction(name: job.kernel) else { fatalError("Kernel missing") }
        pipelines[job.kernel] = try device.makeComputePipelineState(function: function)
    }
    let pipeline = pipelines[job.kernel]!
    let outputIndex = job.outputBufferIndex ?? 1
    guard job.buffers.indices.contains(outputIndex) else { fatalError("Invalid output buffer index") }
    var buffers: [MTLBuffer] = []
    for (index, name) in job.buffers.enumerated() {
        if index == outputIndex {
            if let slot = slots[job.output] {
                if storage[slot] == nil {
                    storage[slot] = device.makeBuffer(length: capacity[slot], options: .storageModeShared)
                }
                guard let output = storage[slot] else { fatalError("Metal buffer allocation failed") }
                buffers.append(output)
            } else {
                buffers.append(device.makeBuffer(length: job.outputBytes, options: .storageModeShared)!)
            }
        } else if let slot = slots[name], let existing = storage[slot] {
            buffers.append(existing)
        } else {
            let data = try Data(contentsOf: root.appendingPathComponent(name))
            let buffer = data.withUnsafeBytes { bytes in
                device.makeBuffer(bytes: bytes.baseAddress!, length: data.count, options: .storageModeShared)!
            }
            buffers.append(buffer)
        }
    }
    let command = queue.makeCommandBuffer()!
    let encoder = command.makeComputeCommandEncoder()!
    encoder.setComputePipelineState(pipeline)
    for (index, buffer) in buffers.enumerated() { encoder.setBuffer(buffer, offset: 0, index: index) }
    let width = job.gridWidth ?? job.pixels
    let height = job.gridHeight ?? 1
    guard width > 0 && height > 0 && width * height == job.pixels else {
        fatalError("Invalid dispatch dimensions")
    }
    // A 2D group lets neighboring noise-reduction windows share cached rows.
    let maxThreads = pipeline.maxTotalThreadsPerThreadgroup
    let group = job.kernel.hasPrefix("recoveredNR") && maxThreads >= 128
        ? MTLSize(width: 32, height: 4, depth: 1)
        : MTLSize(width: min(64, maxThreads), height: 1, depth: 1)
    encoder.dispatchThreads(MTLSize(width: width, height: height, depth: 1), threadsPerThreadgroup: group)
    encoder.endEncoding()
    command.commit()
    command.waitUntilCompleted()
    guard command.status == .completed else { fatalError("GPU failed: \(String(describing: command.error))") }
    if !pruneIntermediates || job.output == finalOutput {
        try withExtendedLifetime(buffers[outputIndex]) { output in
            try Data(bytesNoCopy: output.contents(), count: job.outputBytes, deallocator: .none)
                .write(to: root.appendingPathComponent(job.output))
        }
    }
}
let recoveredCount = jobs.filter { $0.kernel.hasPrefix("recovered") }.count
print("Executed \(jobs.count - recoveredCount) original-kernel jobs and \(recoveredCount) independent-kernel jobs on \(device.name)")
