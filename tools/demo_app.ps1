param(
    [int]$Width = 1920,
    [int]$Height = 1032
)

Add-Type -AssemblyName PresentationFramework
Add-Type -AssemblyName PresentationCore
Add-Type -AssemblyName WindowsBase
Add-Type -AssemblyName UIAutomationTypes

[xml]$xaml = @'
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Denn Task Board"
        WindowStyle="None" ResizeMode="NoResize" Topmost="True"
        ShowInTaskbar="True" Background="#0B1220">
  <Grid ClipToBounds="True">
    <Grid.Background>
      <LinearGradientBrush StartPoint="0,0" EndPoint="1,1">
        <GradientStop Color="#0B1220" Offset="0"/>
        <GradientStop Color="#101D35" Offset="0.55"/>
        <GradientStop Color="#0B1220" Offset="1"/>
      </LinearGradientBrush>
    </Grid.Background>

    <!-- ambient glows -->
    <Ellipse Width="620" Height="620" HorizontalAlignment="Right" VerticalAlignment="Top"
             Margin="0,-260,-220,0" Opacity="0.55">
      <Ellipse.Fill>
        <RadialGradientBrush>
          <GradientStop Color="#2563EB" Offset="0"/>
          <GradientStop Color="#000B1220" Offset="1"/>
        </RadialGradientBrush>
      </Ellipse.Fill>
      <Ellipse.Effect><BlurEffect Radius="80"/></Ellipse.Effect>
    </Ellipse>
    <Ellipse Width="520" Height="520" HorizontalAlignment="Left" VerticalAlignment="Bottom"
             Margin="-240,0,0,-260" Opacity="0.45">
      <Ellipse.Fill>
        <RadialGradientBrush>
          <GradientStop Color="#0EA5E9" Offset="0"/>
          <GradientStop Color="#000B1220" Offset="1"/>
        </RadialGradientBrush>
      </Ellipse.Fill>
      <Ellipse.Effect><BlurEffect Radius="90"/></Ellipse.Effect>
    </Ellipse>

    <!-- top brand bar -->
    <Grid VerticalAlignment="Top" Margin="72,46,72,0" Height="72">
      <StackPanel Orientation="Horizontal" VerticalAlignment="Center">
        <Border Width="52" Height="52" CornerRadius="14">
          <Border.Background>
            <LinearGradientBrush StartPoint="0,0" EndPoint="1,1">
              <GradientStop Color="#38BDF8" Offset="0"/>
              <GradientStop Color="#2563EB" Offset="1"/>
            </LinearGradientBrush>
          </Border.Background>
          <TextBlock Text="d" Foreground="White" FontSize="34" FontWeight="Bold"
                     FontFamily="Segoe UI" HorizontalAlignment="Center" VerticalAlignment="Center"/>
        </Border>
        <StackPanel Margin="18,0,0,0" VerticalAlignment="Center">
          <TextBlock FontFamily="Segoe UI" FontSize="26" FontWeight="SemiBold" Foreground="#F8FAFC">
            <Run Text="denn"/><Run Text=" computer-use" Foreground="#93C5FD" FontWeight="Normal"/>
          </TextBlock>
          <TextBlock Text="Accessibility-tree-first desktop control for AI agents"
                     FontFamily="Segoe UI" FontSize="15" Foreground="#94A3B8" Margin="0,3,0,0"/>
        </StackPanel>
      </StackPanel>
    </Grid>

    <!-- main content -->
    <Grid Margin="72,146,72,56">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="1140"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>

      <!-- task card -->
      <Border Grid.Column="0" Background="#F8FAFC" CornerRadius="26" Padding="44,36,44,32">
        <Border.Effect>
          <DropShadowEffect Color="#000000" BlurRadius="40" ShadowDepth="12" Opacity="0.35"/>
        </Border.Effect>
        <Grid>
          <Grid.RowDefinitions>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="*"/>
          </Grid.RowDefinitions>

          <Grid Grid.Row="0" Margin="0,0,0,10">
            <StackPanel Orientation="Horizontal" VerticalAlignment="Center">
              <TextBlock Text="Launch checklist" FontFamily="Segoe UI" FontSize="34" FontWeight="Bold" Foreground="#0F172A"/>
            </StackPanel>
            <Border HorizontalAlignment="Right" VerticalAlignment="Center" Background="#DCFCE7"
                    BorderBrush="#86EFAC" BorderThickness="1" CornerRadius="14" Padding="14,6">
              <StackPanel Orientation="Horizontal">
                <Ellipse Width="9" Height="9" Fill="#22C55E" VerticalAlignment="Center" Margin="0,0,8,0"/>
                <TextBlock Text="LIVE UIA DEMO" FontFamily="Consolas" FontSize="13" FontWeight="Bold" Foreground="#166534"/>
              </StackPanel>
            </Border>
          </Grid>

          <TextBlock x:Name="StatusText" Grid.Row="1" Text="Status: Ready" FontFamily="Segoe UI" FontSize="19"
                     FontWeight="SemiBold" Foreground="#0284C7" Margin="0,0,0,22"/>

          <StackPanel Grid.Row="2" Margin="0,0,0,18">
            <TextBlock Text="TASK TITLE" FontFamily="Consolas" FontSize="13" FontWeight="Bold"
                       Foreground="#64748B" Margin="2,0,0,8"/>
            <TextBox x:Name="TaskInput" Height="58" FontFamily="Segoe UI" FontSize="22"
                     Padding="16,10" BorderBrush="#CBD5E1" BorderThickness="2"
                     Background="White" Foreground="#0F172A" VerticalContentAlignment="Center"
                     CaretBrush="#2563EB"/>
          </StackPanel>

          <Grid Grid.Row="3" Margin="0,0,0,16">
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width="340"/>
              <ColumnDefinition Width="*"/>
            </Grid.ColumnDefinitions>
            <StackPanel Grid.Column="0" Margin="0,0,28,0">
              <TextBlock Text="PRIORITY" FontFamily="Consolas" FontSize="13" FontWeight="Bold"
                         Foreground="#64748B" Margin="2,0,0,8"/>
              <ComboBox x:Name="PriorityCombo" Height="48" FontFamily="Segoe UI" FontSize="19"
                        Padding="12,6" Background="White" BorderBrush="#CBD5E1" BorderThickness="2"
                        VerticalContentAlignment="Center"/>
            </StackPanel>
            <StackPanel Grid.Column="1">
              <TextBlock Text="MODE" FontFamily="Consolas" FontSize="13" FontWeight="Bold"
                         Foreground="#64748B" Margin="2,0,0,8"/>
              <StackPanel Orientation="Horizontal" Margin="2,4,0,0">
                <RadioButton x:Name="DesignRadio" Content="Design" FontFamily="Segoe UI" FontSize="19"
                             Foreground="#1E293B" GroupName="ModeGroup" Margin="0,0,34,0" IsChecked="True"/>
                <RadioButton x:Name="EngineeringRadio" Content="Engineering" FontFamily="Segoe UI" FontSize="19"
                             Foreground="#1E293B" GroupName="ModeGroup"/>
              </StackPanel>
            </StackPanel>
          </Grid>

          <CheckBox Grid.Row="4" x:Name="NotifyCheck" Content="Notify team when tasks are added"
                    FontFamily="Segoe UI" FontSize="19" Foreground="#1E293B" Margin="2,0,0,20"/>

          <StackPanel Grid.Row="5" Orientation="Horizontal" Margin="0,0,0,22">
            <Button x:Name="AddButton" Content="Add task" Width="190" Height="54"
                    FontFamily="Segoe UI" FontSize="20" FontWeight="SemiBold"
                    Foreground="White" Background="#2563EB" BorderThickness="0" Cursor="Hand">
              <Button.Resources>
                <Style TargetType="Border">
                  <Setter Property="CornerRadius" Value="12"/>
                </Style>
              </Button.Resources>
            </Button>
            <Button x:Name="ClearButton" Content="Clear" Width="130" Height="54" Margin="16,0,0,0"
                    FontFamily="Segoe UI" FontSize="20" FontWeight="SemiBold"
                    Foreground="#334155" Background="#E2E8F0" BorderThickness="0" Cursor="Hand">
              <Button.Resources>
                <Style TargetType="Border">
                  <Setter Property="CornerRadius" Value="12"/>
                </Style>
              </Button.Resources>
            </Button>
            <TextBlock x:Name="CountText" Text="0 tasks" FontFamily="Consolas" FontSize="16"
                       Foreground="#64748B" VerticalAlignment="Center" Margin="24,0,0,0"/>
          </StackPanel>

          <Grid Grid.Row="6">
            <Grid.RowDefinitions>
              <RowDefinition Height="Auto"/>
              <RowDefinition Height="*"/>
            </Grid.RowDefinitions>
            <TextBlock Grid.Row="0" Text="TASKS" FontFamily="Consolas" FontSize="13" FontWeight="Bold"
                       Foreground="#64748B" Margin="2,0,0,8"/>
            <Border Grid.Row="1" CornerRadius="14" BorderBrush="#CBD5E1" BorderThickness="2" Background="White">
              <ListBox x:Name="TaskList" Margin="4" BorderThickness="0" Background="Transparent"
                       FontFamily="Segoe UI" FontSize="19" Foreground="#0F172A"/>
            </Border>
          </Grid>
        </Grid>
      </Border>

      <!-- side info cards: keep the top-right clear for the live HUD -->
      <StackPanel Grid.Column="1" Margin="48,150,0,0" VerticalAlignment="Top">
        <Border Background="#0F172A" BorderBrush="#1E3A5F" BorderThickness="1" CornerRadius="20" Padding="28,24">
          <StackPanel>
            <TextBlock Text="WHY IT'S FAST" FontFamily="Consolas" FontSize="14" FontWeight="Bold"
                       Foreground="#38BDF8" Margin="0,0,0,18"/>
            <StackPanel Orientation="Horizontal" Margin="0,0,0,16">
              <TextBlock Text="~0.2s" FontFamily="Segoe UI" FontSize="32" FontWeight="Bold"
                         Foreground="#F8FAFC" Width="132"/>
              <TextBlock Text="median snapshot on a 23-node Win32 window" FontFamily="Segoe UI"
                         FontSize="16" Foreground="#94A3B8" TextWrapping="Wrap" Width="270" VerticalAlignment="Center"/>
            </StackPanel>
            <StackPanel Orientation="Horizontal" Margin="0,0,0,16">
              <TextBlock Text="~0.35s" FontFamily="Segoe UI" FontSize="32" FontWeight="Bold"
                         Foreground="#F8FAFC" Width="132"/>
              <TextBlock Text="semantic act + fresh snapshot + diff" FontFamily="Segoe UI"
                         FontSize="16" Foreground="#94A3B8" TextWrapping="Wrap" Width="270" VerticalAlignment="Center"/>
            </StackPanel>
            <StackPanel Orientation="Horizontal">
              <TextBlock Text="0" FontFamily="Segoe UI" FontSize="32" FontWeight="Bold"
                         Foreground="#F8FAFC" Width="132"/>
              <TextBlock Text="mouse moves or focus steals for semantic actions" FontFamily="Segoe UI"
                         FontSize="16" Foreground="#94A3B8" TextWrapping="Wrap" Width="270" VerticalAlignment="Center"/>
            </StackPanel>
          </StackPanel>
        </Border>

        <Border Background="#0F172A" BorderBrush="#1E3A5F" BorderThickness="1" CornerRadius="20"
                Padding="28,24" Margin="0,22,0,0">
          <StackPanel>
            <TextBlock Text="SAFE BY DEFAULT" FontFamily="Consolas" FontSize="14" FontWeight="Bold"
                       Foreground="#86EFAC" Margin="0,0,0,16"/>
            <TextBlock Text="Ctrl+Alt+P  pause anytime" FontFamily="Consolas" FontSize="16"
                       Foreground="#E2E8F0" Margin="0,0,0,10"/>
            <TextBlock Text="Allow / Deny  before real mouse or keyboard input" FontFamily="Consolas"
                       FontSize="16" Foreground="#E2E8F0" Margin="0,0,0,10"/>
            <TextBlock Text="Snapshot-scoped refs  never guess coordinates" FontFamily="Consolas"
                       FontSize="16" Foreground="#E2E8F0"/>
          </StackPanel>
        </Border>

        <TextBlock Text="github.com/DennLiang/denn-computer-use" FontFamily="Consolas" FontSize="15"
                   Foreground="#64748B" Margin="4,24,0,0"/>
      </StackPanel>
    </Grid>
  </Grid>
</Window>
'@

$reader = New-Object System.Xml.XmlNodeReader $xaml
$window = [Windows.Markup.XamlReader]::Load($reader)
$window.Width = $Width
$window.Height = $Height
$window.Left = 0
$window.Top = 0

$taskInput = $window.FindName("TaskInput")
$priorityCombo = $window.FindName("PriorityCombo")
$designRadio = $window.FindName("DesignRadio")
$engineeringRadio = $window.FindName("EngineeringRadio")
$notifyCheck = $window.FindName("NotifyCheck")
$addButton = $window.FindName("AddButton")
$clearButton = $window.FindName("ClearButton")
$taskList = $window.FindName("TaskList")
$countText = $window.FindName("CountText")

foreach ($item in @("Low", "Medium", "High")) {
    [void]$priorityCombo.Items.Add($item)
}
$priorityCombo.SelectedIndex = 0

# Explicit UIA names so automation works across locales.
$automationType = [System.Windows.Automation.AutomationProperties]
$automationType::SetName($taskInput, "Task title")
$automationType::SetName($priorityCombo, "Priority")
$automationType::SetName($designRadio, "Design")
$automationType::SetName($engineeringRadio, "Engineering")
$automationType::SetName($notifyCheck, "Notify team")
$automationType::SetName($addButton, "Add task")
$automationType::SetName($clearButton, "Clear")
$automationType::SetName($taskList, "Tasks")
$automationType::SetName($countText, "Task count")

function Get-StatusBlock {
    return $window.FindName("StatusText")
}

$addButton.Add_Click({
    $title = $taskInput.Text.Trim()
    if ([string]::IsNullOrWhiteSpace($title)) { $title = "Untitled task" }
    $priority = [string]$priorityCombo.SelectedItem
    $mode = "Design"
    if ($engineeringRadio.IsChecked -eq $true) { $mode = "Engineering" }
    $taskList.Items.Add(("{0}   /   {1}   /   {2}" -f $title, $priority, $mode)) | Out-Null
    $taskList.ScrollIntoView($taskList.Items[$taskList.Items.Count - 1])
    $countText.Text = "{0} task{1}" -f $taskList.Items.Count, $(if ($taskList.Items.Count -eq 1) { "" } else { "s" })
    $status = $window.FindName("StatusText")
    if ($status) { $status.Text = "Status: Added $title" }
    $taskInput.Text = ""
})

$clearButton.Add_Click({
    $taskList.Items.Clear()
    $taskInput.Text = ""
    $countText.Text = "0 tasks"
    $status = $window.FindName("StatusText")
    if ($status) { $status.Text = "Status: Cleared" }
})

$window.Add_ContentRendered({
    [Console]::Out.WriteLine("ready pid=$PID")
    [Console]::Out.Flush()
})

$app = New-Object System.Windows.Application
$app.Run($window) | Out-Null