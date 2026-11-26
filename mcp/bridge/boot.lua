-- Boots Path of Building headless for the MCP bridge.
-- Must be run with cwd = <repo>/src and LUA_PATH including ../runtime/lua.
-- Returns the original stdout handle, reserved for protocol lines.

local proto_out = io.stdout

-- Everything PoB prints goes to stderr; stdout carries only protocol lines.
io.output(io.stderr)
local function to_stderr(...)
	local parts = {}
	for i = 1, select("#", ...) do
		parts[i] = tostring((select(i, ...)))
	end
	io.stderr:write(table.concat(parts, "\t"), "\n")
end
print = to_stderr

-- Pure-Lua stand-in for the native lua-utf8 module. PoB only uses it for
-- thousands separators (Common.lua) and caret movement in GUI edit fields.
package.preload["lua-utf8"] = function()
	local u = setmetatable({}, { __index = string })
	local charPattern = "[%z\1-\127\194-\244][\128-\191]*"
	function u.reverse(s)
		local chars = {}
		for ch in s:gmatch(charPattern) do
			table.insert(chars, 1, ch)
		end
		return table.concat(chars)
	end
	-- next(s, i, dir): byte index of the next (dir=1) / previous (dir=-1) UTF-8 lead byte
	function u.next(s, i, dir)
		dir = dir or 1
		i = i or 0
		local j = i + dir
		while j >= 1 and j <= #s do
			local b = s:byte(j)
			if b < 0x80 or b >= 0xC0 then
				return j
			end
			j = j + dir
		end
		return nil
	end
	return u
end

-- PoB source files start with "#@ SimpleGraphic", which this LuaJIT does not skip.
local function stripped_loadfile(path)
	local f, err = io.open(path, "rb")
	if not f then
		return nil, err
	end
	local src = f:read("*a")
	f:close()
	return loadstring((src:gsub("^#[^\n]*", "")), "@" .. path)
end
loadfile = stripped_loadfile
dofile = function(path)
	local fn = assert(stripped_loadfile(path))
	return fn()
end

-- HeadlessWrapper calls io.read on startup errors; that would swallow a protocol line.
local real_read = io.read
io.read = function() return nil end
local ok, err = pcall(dofile, "HeadlessWrapper.lua")
io.read = real_read

-- PoB may redefine ConPrintf; keep it on stderr.
ConPrintf = function(fmt, ...)
	io.stderr:write(string.format(fmt, ...), "\n")
end

local startupError
if not ok then
	startupError = tostring(err)
elseif __mainObject__ and __mainObject__.promptMsg then
	startupError = tostring(__mainObject__.promptMsg)
elseif not build then
	startupError = "build module not available after startup"
end

return proto_out, startupError
