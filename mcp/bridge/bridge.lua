-- MCP bridge: newline-delimited JSON commands on stdin, one JSON reply per line on stdout.
-- Request:  {"id": n, "cmd": "name", "args": {...}}
-- Response: {"id": n, "ok": true, "result": ...} | {"id": n, "ok": false, "error": {type, message, traceback}}

local bridgeDir = arg and arg[0] and arg[0]:match("^(.*)[/\\]") or "."
local function loadLocal(name)
	local fn = assert(loadfile(bridgeDir .. "/" .. name .. ".lua"))
	return fn()
end

local proto_out, startupError = assert(loadfile(bridgeDir .. "/boot.lua"))()
local dkjson = require("dkjson")

local function send(obj)
	proto_out:write(dkjson.encode(obj), "\n")
	proto_out:flush()
end

if startupError then
	send({ ready = false, error = startupError })
	os.exit(1)
end

local bridge = { commands = {}, json = loadLocal("json_out"), dir = bridgeDir, load = loadLocal, null = dkjson.null }

-- Marks a table so it encodes as a JSON object even when empty.
function bridge.object(t)
	return setmetatable(t or {}, { __jsontype = "object" })
end

function bridge.register(name, fn)
	bridge.commands[name] = fn
end

-- Raise a typed error that is reported as {type, message}.
function bridge.fail(errType, message)
	error({ type = errType, message = message }, 0)
end

-- Runs pending recalculation so mainOutput is current.
function bridge.recalc()
	if build.buildFlag then
		runCallback("OnFrame")
	end
end

function bridge.listLoadouts()
	local out = {}
	for i, name in ipairs(build.treeTab:GetSpecList()) do
		out[#out + 1] = { name = name, active = (i == build.treeTab.activeSpec) }
	end
	return out
end

-- Resolves a loadout given by name or 1-based index to {index, name}.
local function resolveLoadout(ref)
	local names = build.treeTab:GetSpecList()
	local index = tonumber(ref)
	if index then
		if index < 1 or index > #names or index % 1 ~= 0 then
			bridge.fail("LoadoutError", ("loadout index %s out of range (1-%d)"):format(tostring(ref), #names))
		end
		return index, names[index]
	end
	if type(ref) ~= "string" then
		bridge.fail("ArgError", "loadout must be a name or a 1-based index")
	end
	for i, name in ipairs(names) do
		if name == ref then
			return i, name
		end
	end
	bridge.fail("LoadoutError", "unknown loadout: " .. ref .. " (see list_loadouts)")
end

function bridge.setLoadout(ref)
	local index, name = resolveLoadout(ref)
	if index == build.treeTab.activeSpec then
		return
	end
	local loadout = build:GetLoadoutByName(name)
	if not loadout then
		bridge.fail("LoadoutError", "unknown loadout: " .. tostring(name))
	end
	loadout.specId = index -- duplicate titles: use the exact spec asked for
	build:SetActiveLoadout(loadout)
	build.buildFlag = true
	bridge.recalc()
end

-- Exact ids of all active sets, so they can be restored regardless of titles.
local function activeSets()
	return {
		spec = build.treeTab.activeSpec,
		item = build.itemsTab.activeItemSetId,
		skill = build.skillsTab.activeSkillSetId,
		config = build.configTab.activeConfigSetId,
	}
end

local function restoreSets(sets)
	if build.treeTab.activeSpec ~= sets.spec then
		build.treeTab:SetActiveSpec(sets.spec, true)
	end
	if build.itemsTab.activeItemSetId ~= sets.item then
		build.itemsTab:SetActiveItemSet(sets.item, true)
	end
	if build.skillsTab.activeSkillSetId ~= sets.skill then
		build.skillsTab:SetActiveSkillSet(sets.skill, true)
	end
	if build.configTab.activeConfigSetId ~= sets.config then
		build.configTab:SetActiveConfigSet(sets.config, false, true)
	end
	build:SyncLoadouts()
	build.buildFlag = true
	bridge.recalc()
end

-- Runs fn with the given loadout active, then restores exactly the previously active sets.
function bridge.withLoadout(ref, fn)
	if ref == nil or ref == bridge.null then
		return fn()
	end
	local previous = activeSets()
	local ok, res = pcall(function()
		bridge.setLoadout(ref)
		return fn()
	end)
	local restored, restoreErr = pcall(restoreSets, previous)
	if not restored then
		error("could not restore the active loadout: " .. tostring(restoreErr), 0)
	end
	if not ok then
		error(res, 0)
	end
	return res
end

for _, module in ipairs({ "cmd_build", "cmd_read", "cmd_compare", "cmd_modify", "cmd_import" }) do
	local f = io.open(bridgeDir .. "/" .. module .. ".lua", "rb")
	if f then
		f:close()
		loadLocal(module)(bridge)
	end
end

if os.getenv("POB2_MCP_TEST") == "1" then
	bridge.register("_raise", function(args)
		if args.type then
			bridge.fail(args.type, args.message)
		end
		error("boom")
	end)
	bridge.register("_hang", function()
		while true do end
	end)
end

local function handle(line)
	local req, _, decodeErr = dkjson.decode(line)
	if type(req) ~= "table" then
		return { id = nil, ok = false, error = { type = "ProtocolError", message = "invalid JSON: " .. tostring(decodeErr) } }
	end
	local fn = bridge.commands[req.cmd]
	if not fn then
		return { id = req.id, ok = false, error = { type = "UnknownCommand", message = "unknown command: " .. tostring(req.cmd) } }
	end
	local args = type(req.args) == "table" and req.args or {}
	local traceback
	local ok, res = xpcall(function() return fn(args) end, function(e)
		traceback = debug.traceback()
		return e
	end)
	if ok then
		return { id = req.id, ok = true, result = res }
	end
	if type(res) == "table" and res.type then
		return { id = req.id, ok = false, error = { type = res.type, message = tostring(res.message) } }
	end
	return { id = req.id, ok = false, error = { type = "LuaError", message = tostring(res), traceback = traceback } }
end

send({ ready = true })
for line in io.stdin:lines() do
	if line:match("%S") then
		local resp = handle(line)
		local okEncode, encoded = pcall(dkjson.encode, resp)
		if not okEncode then
			encoded = dkjson.encode({ id = resp.id, ok = false, error = { type = "EncodeError", message = tostring(encoded) } })
		end
		proto_out:write(encoded, "\n")
		proto_out:flush()
	end
end
