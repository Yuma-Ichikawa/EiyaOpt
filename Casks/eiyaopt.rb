# brew tap yuma-ichikawa/eiyaopt https://github.com/Yuma-Ichikawa/EiyaOpt
# brew install --cask eiyaopt
cask "eiyaopt" do
  arch arm: "apple-silicon", intel: "intel"

  version :latest
  sha256 :no_check

  url "https://github.com/Yuma-Ichikawa/EiyaOpt/releases/latest/download/EiyaOpt-mac-#{arch}.dmg"
  name "EiyaOpt"
  desc "Find the best plan under your limits, and prove it"
  homepage "https://github.com/Yuma-Ichikawa/EiyaOpt"

  depends_on :macos

  app "EiyaOpt.app"

  zap trash: "~/Library/Application Support/EiyaOpt"
end
