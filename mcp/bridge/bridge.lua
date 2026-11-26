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

function bridge.activeLoadoutName()
	return build.treeTab:GetSpecList()[build.treeTab.activeSpec]
end

function bridge.setLoadout(name)
	if type(name) ~= "string" then
		bridge.fail("ArgError", "loadout name must be a string")
	end
	if name == bridge.activeLoadoutName() then
		return
	end
	local loadout = build:GetLoadoutByName(name)
	if not loadout or not loadout.specId then
		bridge.fail("LoadoutError", "unknown loadout: " .. name)
	end
	build:SetActiveLoadout(loadout)
	build.buildFlag = true
	bridge.recalc()
end

-- Runs fn with the given loadout active, restoring the previous one afterwards.
function bridge.withLoadout(name, fn)
	if not name then
		return fn()
	end
	local previous = bridge.activeLoadoutName()
	bridge.setLoadout(name)
	local ok, res = pcall(fn)
	pcall(bridge.setLoadout, previous)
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
