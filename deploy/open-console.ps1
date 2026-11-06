# Opens the Brain Console of a console brain (kind = "console") at http://localhost:5173 through an SSM
# port-forwarding tunnel: no public URL, no open port. Leave this window open while you use the console; Ctrl+C
# closes the tunnel.
#
# Needs the AWS CLI with the Session Manager plugin, and a signed-in session (aws sso login --profile <profile>).
#
#   powershell -ExecutionPolicy Bypass -File deploy/open-console.ps1 -Brain lab -AwsProfile nextlane-eu-datamesh-dev
param(
  [Parameter(Mandatory = $true)][string]$Brain,
  [string]$AwsProfile = $env:AWS_PROFILE,
  [string]$Region = 'eu-central-1',
  [string]$Project = 'neurons',
  [string]$Environment = 'poc'
)
$ErrorActionPreference = 'Stop'

# The console refuses any Host other than localhost on its own port (5173), so the local port must be 5173 too.
$port = '5173'
$cluster = "$Project-$Environment"
$common = @('--region', $Region)
if ($AwsProfile) { $common += @("--profile", $AwsProfile) }

$taskArn = aws ecs list-tasks @common --cluster $cluster --service-name $Brain --desired-status RUNNING --query 'taskArns[0]' --output text
if (-not $taskArn -or $taskArn -eq 'None') { throw "No running task for brain '$Brain' in cluster '$cluster'." }
$taskId = $taskArn.Split('/')[-1]

$task = aws ecs describe-tasks @common --cluster $cluster --tasks $taskArn --output json | ConvertFrom-Json
$console = $task.tasks[0].containers | Where-Object { $_.name -eq 'console' }
if (-not $console) { throw "Brain '$Brain' has no console container: is it kind = ""console""?" }
$agent = $console.managedAgents | Where-Object { $_.name -eq 'ExecuteCommandAgent' }
if ($agent.lastStatus -ne 'RUNNING') { throw "ECS Exec is not ready on the console yet (agent: $($agent.lastStatus)). Try again in a minute." }

$parameters = '{"portNumber":["' + $port + '"],"localPortNumber":["' + $port + '"]}'
Write-Host "Brain console of '$Brain': http://localhost:$port  (Ctrl+C closes the tunnel)"
aws ssm start-session @common --target "ecs:${cluster}_${taskId}_$($console.runtimeId)" `
  --document-name AWS-StartPortForwardingSession --parameters $parameters
