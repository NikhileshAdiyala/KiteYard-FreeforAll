'use strict'
const byId = id => document.getElementById(id)
let target = 'local'
const targets = {
  local: ['Local setup', 'Use Linux with Python 3.10+, rootless Podman 4.9+ and cgroups v2.'],
  aws: ['AWS EC2 setup', 'Use AWS CLI v2, OpenSSH and your default Ed25519 key. Check the account before applying.'],
  azure: ['Azure setup', 'Use Azure CLI, OpenSSH and your default Ed25519 key. Check the subscription before applying.'],
  ssh: ['Linux VM setup', 'Use a dedicated Ubuntu VM with your SSH key and inbound access restricted to your IP.']
}
const regions = {aws:'ap-south-1', azure:'centralindia'}
const hosted = location.protocol === 'http:' && ['127.0.0.1','localhost'].includes(location.hostname)
byId('download').hidden = byId('legacy').hidden = !hosted
function step(title, commands, help) {
  const el = document.createElement('section')
  el.className = 'step'
  const header = document.createElement('div')
  header.className = 'stephead'
  const label = document.createElement('h3')
  label.textContent = (byId('steps').childElementCount + 1) + '. ' + title
  header.append(label)
  el.append(header)
  if (commands) {
    const code = document.createElement('pre')
    code.textContent = commands
    const copy = document.createElement('button')
    copy.textContent = 'Copy'
    copy.setAttribute('aria-label', 'Copy ' + title)
    copy.onclick = async () => {
      try {
        await navigator.clipboard.writeText(commands)
        copy.textContent = 'Copied'
      } catch {
        const range = document.createRange()
        range.selectNodeContents(code)
        window.getSelection().removeAllRanges()
        window.getSelection().addRange(range)
        copy.textContent = 'Select & copy'
      }
      setTimeout(() => copy.textContent = 'Copy', 1800)
    }
    header.append(copy)
    el.append(code)
  }
  if (help) {
    const note = document.createElement('p')
    note.textContent = help
    el.append(note)
  }
  byId('steps').append(el)
}
function render() {
  const val = id => byId(id).value.trim()
  const aws = target === 'aws', azure = target === 'azure', vm = aws || azure
  const sample = val('source') === 'demo', keep = byId('retain').checked
  const folder = sample ? 'examples/inbox' : val('folder')
  const region = val('region'), name = val('vm'), ip = val('ip'), host = val('host')
  const validName = s => /^[a-z][a-z0-9-]{0,39}$/.test(s)
  byId('config').textContent = targets[target][0]
  byId('requirements').textContent = targets[target][1]
  byId('vmRow').hidden = !vm
  byId('sshRow').hidden = target !== 'ssh'
  byId('folderRow').hidden = sample
  byId('dataRow').hidden = !keep
  byId('steps').replaceChildren()
  byId('error').textContent = ''
  byId('note').className = vm ? 'cost' : ''
  byId('note').textContent = aws ? 'AWS charges begin when you apply. The VM schedules a stop after two hours. Delete the stack to remove its disk.'
    : azure ? 'Azure charges begin when you apply. This VM stays on until you stop or delete it.'
    : target === 'ssh' ? 'This uses a VM you manage. Its provider controls billing, networking and shutdown.'
    : 'Each run starts a new container. The first run may download the image. Your agent starts offline by default.'
  const error = text => { byId('error').textContent = text }
  if (!/^[a-zA-Z0-9_][a-zA-Z0-9_./-]*$/.test(folder) || folder.includes('..'))
    return error('Enter a relative folder path using letters, numbers, dots, slashes, underscores or hyphens.')
  if (keep && !validName(val('data')) || vm && !validName(name))
    return error('Names start with a lowercase letter and use up to 40 lowercase letters, digits or hyphens.')
  if (vm && !(aws ? /^[a-z]{2}(-[a-z]+)+-[0-9]+$/ : /^[a-z][a-z0-9]+$/).test(region))
    return error('Use a region code such as ' + regions[target] + '.')
  const newAgent = val('source') === 'new'
  step(newAgent ? 'Create your agent' : 'Check your agent',
    (newAgent ? './kiteyard init ' + folder + '\n' : '') + './kiteyard run ' + folder + ' --check',
    newAgent ? 'Replace agent.py with your code. Edit agent.json to set the image, startup command and files.' :
    sample ? 'The sample reads support tickets and assigns a queue. Edit routes.json to change the rules.' :
    'Review the image, command and file list. Only the listed files go to the sandbox.')
  let flags = ''
  if (vm) {
    if (ip && (ip.split('.').length !== 4 || ip.split('.').some(n => !/^(0|[1-9][0-9]{0,2})$/.test(n) || Number(n) > 255)))
      return error('Enter one IPv4 address without a CIDR suffix.')
    const command = (aws ? './kiteyard up ' + name + ' --region ' : 'python3 infra/azure.py ' + name + ' --location ') + region + ' --ip ' + (ip || '203.0.113.7')
    step('Preview the VM', command, ip ? 'Review the plan. Add --apply to this command only when ready to start billing.' : 'This preview uses a documentation IP. Enter your public IPv4 address on the left to prepare deployment.')
    if (!ip) return
    if (aws) flags = ' --aws ' + name + ' --region ' + region
    else {
      step('Connect to the new VM', '', 'After applying, verify the SSH fingerprint in Azure and follow the login command printed by the helper. Replace VM_IP below with the public IP it returns.')
      flags = ' --ssh operator@VM_IP'
    }
  }
  if (target === 'ssh') {
    step('Prepare the VM', '', 'Supply infra/cloud-init.yaml as user data when creating the VM. Verify its SSH fingerprint in your provider console before logging in once.')
    if (!host) return
    if (!/^(?:[a-zA-Z0-9_][a-zA-Z0-9_.-]*@)?[a-zA-Z0-9][a-zA-Z0-9_.-]*$/.test(host))
      return error('Use user@hostname or a trusted SSH alias.')
    flags = ' --ssh ' + host
  }
  const run = './kiteyard run ' + folder + flags + (keep ? ' --workspace ' + val('data') : '')
  const input = sample ? run + ' < examples/inbox/tickets.json' : newAgent ? "echo 'Hello from KiteYard' | " + run : run + ' < input.txt'
  step('Check the runtime and run', './kiteyard doctor' + flags + '\n' + input,
    (val('source') === 'own' ? 'Replace input.txt with your task file. ' : '') + (keep ? 'Only /workspace persists. Use the same name on this host to reopen it.' : 'Save the output in your terminal. The temporary workspace disappears when the job ends.'))
  if (aws) step('Check or remove the VM', './kiteyard status ' + name + ' --region ' + region,
    'When finished, run ./kiteyard down ' + name + ' --confirm ' + name + ' --region ' + region + ' to permanently delete the VM and its files.')
  if (azure) step('Review the resource group', 'az resource list -g kiteyard-' + name + ' -o table',
    'After verifying the group contains only this sandbox, use az group delete -n kiteyard-' + name + ' to remove all its resources.')
}
byId('options').onsubmit = e => e.preventDefault()
byId('options').oninput = render
for (const button of document.querySelectorAll('[data-target]')) {
  button.onclick = () => {
    if (target in regions) regions[target] = byId('region').value
    target = button.dataset.target
    byId('region').value = regions[target] || ''
    for (const item of document.querySelectorAll('[data-target]'))
      item.setAttribute('aria-pressed', String(item === button))
    render()
  }
}
render()
