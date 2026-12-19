$Deck = $env:R7_DECK
$Folder = $env:R7_FOLDER
$ErrorActionPreference = 'Stop'
$app = New-Object -ComObject PowerPoint.Application
$doc = $null
try {
    $doc = $app.Presentations.Open($Deck, -1, 0, 0)
    $pages = foreach ($slide in $doc.Slides) {
        $file = 'slide_{0:D2}.png' -f $slide.SlideIndex
        $slide.Export((Join-Path $Folder $file), 'PNG', 1600, [int](1600 * $doc.PageSetup.SlideHeight / $doc.PageSetup.SlideWidth))
        $frames = foreach ($shape in $slide.Shapes) {
            if ($shape.HasTextFrame -and $shape.TextFrame.HasText) {
                $tr = $shape.TextFrame.TextRange
                $dx = $tr.BoundLeft - $shape.Left
                $dy = $tr.BoundTop - $shape.Top
                $spill = [Math]::Max([double](-$dx), [double](-$dy))
                $spill = [Math]::Max($spill, [double]($dx + $tr.BoundWidth - $shape.Width))
                $spill = [Math]::Max($spill, [double]($dy + $tr.BoundHeight - $shape.Height))
                @{id=$shape.Id; spill_pt=[Math]::Round($spill,2); width=$tr.BoundWidth; height=$tr.BoundHeight}
            }
        }
        @{file=$file; frames=@($frames)}
    }
    @{version=$app.Version; pages=@($pages)} | ConvertTo-Json -Depth 6 | Set-Content -Encoding UTF8 -LiteralPath (Join-Path $Folder 'bounds.json')
} finally {
    if ($null -ne $doc) { $doc.Close() }
    [void][Runtime.InteropServices.Marshal]::ReleaseComObject($app)
}
