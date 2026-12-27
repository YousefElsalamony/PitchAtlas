param([string]$Message = "Update PitchAtlas")
git add -A
git commit -m $Message
git push origin main