# MacBook Pro only; loaded by darwin.rb

cask("audacity")
cask("elgato-capture-device-utility")
cask("elgato-control-center")
cask("elgato-stream-deck")
cask("firefox")
cask("iina")
cask("obs")
cask("qflipper")
cask("raspberry-pi-imager")
cask("rode-central")
cask("sublime-text")

# the Windows VM; qemu brings qemu-img for its disk
cask("utm")
brew("qemu")
# file share for the VM: the macOS SMB server breaks on large directory listings
brew("samba")
# relays the WSL tunnel port to the LAN address for the phone; the launchd agent is a local file
brew("socat")

# software KVM over a Pi Zero and the Elgato capture card above; the cask also
# links the `kvmzero` CLI
cask("pkarpovich/apps/kvmzero", trusted: true)

# tuclaw-client carries a .swiftlint.yml
brew("swiftlint")

# several Xcode versions side by side: the App Store installs only the newest
# and replaces it in place, so switching SDKs would mean reinstalling
brew("xcodes")

# not here: kindle-comic-converter, teeworlds and via. Their casks were disabled
# on 2026-09-01 for failing the Gatekeeper check; the apps stay hand-installed
