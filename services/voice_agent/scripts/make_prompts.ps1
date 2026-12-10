# Records the voice agent's spoken prompts with the Windows "Heera" (Indian English) voice and
# writes them as 8 kHz 16-bit mono PCM into src/voice_agent/assets. Windows only; run from the
# repo root:  powershell -File services/voice_agent/scripts/make_prompts.ps1
# Replace these with professionally recorded (and Hindi) prompts when available:
#   ffmpeg -i confirm.mp3 -ar 8000 -ac 1 -f s16le services/voice_agent/src/voice_agent/assets/confirm.raw
$ErrorActionPreference = "Stop"
$assets = Join-Path $PSScriptRoot "..\src\voice_agent\assets"
$tmp = Join-Path ([IO.Path]::GetTempPath()) "awaaz-prompts"
New-Item -ItemType Directory -Force $tmp | Out-Null

$prompts = [ordered]@{
  welcome   = "Namaste. Welcome to Awaaz Setu. After the tone, please tell us your complaint, and where the problem is."
  confirm   = "Thank you. To register this complaint, press 1. To cancel, press 2."
  filed     = "Your complaint has been registered. Thank you for calling Awaaz Setu."
  cancelled = "Your complaint has been cancelled. Thank you for calling."
}

Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.DataReader, Windows.Storage.Streams, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq "AsTask" -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq "IAsyncOperation``1" })[0]
function Wait-Op($op, [Type]$type) {
  $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $task.Wait(-1) | Out-Null; $task.Result
}

$synth = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
$synth.Voice = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices |
  Where-Object { $_.DisplayName -like "*Heera*" } | Select-Object -First 1
if (-not $synth.Voice) { throw "Install the 'English (India)' speech voice (Heera) first." }
$synth.Options.SpeakingRate = 0.9

foreach ($name in $prompts.Keys) {
  $stream = Wait-Op ($synth.SynthesizeTextToStreamAsync($prompts[$name])) ([Windows.Media.SpeechSynthesis.SpeechSynthesisStream])
  $reader = New-Object Windows.Storage.Streams.DataReader($stream.GetInputStreamAt(0))
  $size = [uint32]$stream.Size
  $null = Wait-Op ($reader.LoadAsync($size)) ([uint32])
  $bytes = New-Object byte[] $size
  $reader.ReadBytes($bytes)
  [IO.File]::WriteAllBytes((Join-Path $tmp "$name.wav"), $bytes)
}

# Resample WAV -> raw 8 kHz 16-bit mono (audioop ships with Python 3.12).
$convert = @"
import audioop, sys, wave
from pathlib import Path
src, dst = Path(sys.argv[1]), Path(sys.argv[2])
for wav in sorted(src.glob('*.wav')):
    with wave.open(str(wav)) as w:
        ch, sw, rate, data = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.readframes(w.getnframes())
    if sw != 2: data = audioop.lin2lin(data, sw, 2)
    if ch == 2: data = audioop.tomono(data, 2, 0.5, 0.5)
    data, _ = audioop.ratecv(data, 2, 1, rate, 8000, None)
    (dst / (wav.stem + '.raw')).write_bytes(data[: len(data) - len(data) % 2])
    print(wav.stem, round(len(data) / 16000, 1), 's')
"@
python -W ignore -c $convert $tmp $assets
