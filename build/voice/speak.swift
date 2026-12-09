// Batch text-to-speech for the Navigator's voice prompts.
//   speak <list.tsv> <outdir>      list lines: key<TAB>text   → outdir/<key>.aac (ADTS AAC, mono)
// Keeps one synthesizer loaded (the `say` command takes ~1 s per call just to start), trims the
// silence around each clip so stitched prompts sound continuous, and skips clips already made.
import AVFoundation
import AudioToolbox

let args = CommandLine.arguments
guard args.count == 3 else { fputs("usage: speak list.tsv outdir\n", stderr); exit(2) }
let lines = try! String(contentsOfFile: args[1], encoding: .utf8).split(separator: "\n")
let outDir = URL(fileURLWithPath: args[2])
let synth = AVSpeechSynthesizer()
let voice = AVSpeechSynthesisVoice(identifier: "com.apple.voice.compact.en-US.Samantha") ?? AVSpeechSynthesisVoice(language: "en-US")

func synthesize(_ text: String) -> (samples: [Float], rate: Double) {
    let u = AVSpeechUtterance(string: text)
    u.voice = voice
    u.rate = 0.52
    var samples = [Float](); var rate = 22050.0
    let done = DispatchSemaphore(value: 0)
    synth.write(u) { buf in
        guard let pcm = buf as? AVAudioPCMBuffer else { return }
        if pcm.frameLength == 0 { done.signal(); return }
        rate = pcm.format.sampleRate
        let n = Int(pcm.frameLength)
        if let f = pcm.floatChannelData { samples.append(contentsOf: UnsafeBufferPointer(start: f[0], count: n)) }
        else if let i = pcm.int16ChannelData { for k in 0..<n { samples.append(Float(i[0][k]) / 32768) } }
    }
    while done.wait(timeout: .now()) == .timedOut { RunLoop.current.run(until: Date().addingTimeInterval(0.005)) }
    return (samples, rate)
}

func trim(_ s: [Float], rate: Double) -> [Float] {
    let thr: Float = 0.012; let pad = Int(rate * 0.03)
    guard let a = s.firstIndex(where: { abs($0) > thr }), let b = s.lastIndex(where: { abs($0) > thr }) else { return s }
    return Array(s[max(0, a - pad)...min(s.count - 1, b + pad)])
}

func writeAAC(_ s: [Float], rate: Double, to url: URL) {
    var out = AudioStreamBasicDescription(mSampleRate: rate, mFormatID: kAudioFormatMPEG4AAC, mFormatFlags: 0, mBytesPerPacket: 0,
                                          mFramesPerPacket: 1024, mBytesPerFrame: 0, mChannelsPerFrame: 1, mBitsPerChannel: 0, mReserved: 0)
    var pcm = AudioStreamBasicDescription(mSampleRate: rate, mFormatID: kAudioFormatLinearPCM,
                                          mFormatFlags: kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked, mBytesPerPacket: 4,
                                          mFramesPerPacket: 1, mBytesPerFrame: 4, mChannelsPerFrame: 1, mBitsPerChannel: 32, mReserved: 0)
    var file: ExtAudioFileRef?
    var st = ExtAudioFileCreateWithURL(url as CFURL, kAudioFileAAC_ADTSType, &out, nil, AudioFileFlags.eraseFile.rawValue, &file)
    guard st == noErr, let f = file else { fputs("create failed \(st) \(url.lastPathComponent)\n", stderr); return }
    st = ExtAudioFileSetProperty(f, kExtAudioFileProperty_ClientDataFormat, UInt32(MemoryLayout.size(ofValue: pcm)), &pcm)
    var conv: AudioConverterRef?; var sz = UInt32(MemoryLayout<AudioConverterRef?>.size)
    if ExtAudioFileGetProperty(f, kExtAudioFileProperty_AudioConverter, &sz, &conv) == noErr, let c = conv {
        var br: UInt32 = 24000
        AudioConverterSetProperty(c, kAudioConverterEncodeBitRate, UInt32(MemoryLayout.size(ofValue: br)), &br)
        var nilCfg: CFArray? = nil
        ExtAudioFileSetProperty(f, kExtAudioFileProperty_ConverterConfig, UInt32(MemoryLayout<CFArray?>.size), &nilCfg)
    }
    var data = s
    data.withUnsafeMutableBytes { raw in
        var list = AudioBufferList(mNumberBuffers: 1, mBuffers: AudioBuffer(mNumberChannels: 1, mDataByteSize: UInt32(raw.count), mData: raw.baseAddress))
        ExtAudioFileWrite(f, UInt32(s.count), &list)
    }
    ExtAudioFileDispose(f)
}

var made = 0
for line in lines {
    let parts = line.split(separator: "\t", maxSplits: 1)
    guard parts.count == 2 else { continue }
    let url = outDir.appendingPathComponent("\(parts[0]).aac")
    if FileManager.default.fileExists(atPath: url.path) { continue }
    let (s, rate) = synthesize(String(parts[1]))
    if s.isEmpty { fputs("no audio: \(parts[1])\n", stderr); continue }
    writeAAC(trim(s, rate: rate), rate: rate, to: url)
    made += 1
}
print("made \(made)")
