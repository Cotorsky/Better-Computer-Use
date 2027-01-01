# Plain WPF sample. No listener, custom provider, status export or event handler.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName PresentationFramework
$window = [Windows.Markup.XamlReader]::Parse(@'
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Width="420" Height="460" Title="Preferences" Left="120" Top="120"
        ShowActivated="False" WindowStartupLocation="Manual">
  <StackPanel Margin="16">
    <CheckBox x:Name="Outline" Content="Show outline" Height="32" />
    <TextBox x:Name="Notes" Text="Original" Height="32" />
    <ListBox x:Name="Examples" Height="200" SelectionMode="Single" />
    <PasswordBox x:Name="Private" Height="28" />
    <TextBox x:Name="ReadOnly" Text="Reference" Height="32" IsReadOnly="True" />
  </StackPanel>
</Window>
'@)
$items = $window.FindName('Examples')
if ($env:WPF_SAMPLE_INITIAL -eq 'nonvirtual') { [Windows.Controls.VirtualizingPanel]::SetIsVirtualizing($items,$false) }
for ($i=0; $i -lt 40; $i++) { [void]$items.Items.Add("Example " + $i.ToString("00")) }
$items.SelectedIndex = 0
$edit = $window.FindName('Notes')
switch ($env:WPF_SAMPLE_INITIAL) {
    'selection' { $edit.Select(1,3) }
    'middle' { $edit.CaretIndex=2 }
    'blank' { $edit.Clear() }
    'readonly' { $edit.IsReadOnly=$true }
    default { $edit.CaretIndex=$edit.Text.Length }
}
$app = [Windows.Application]::new()
[void]$app.Run($window)
