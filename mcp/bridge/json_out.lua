-- Helpers for turning PoB tables into JSON-safe values.
local M = {}

local function finite(v)
	return v == v and v ~= math.huge and v ~= -math.huge
end
M.finite = finite

-- Finite numbers of a table (e.g. calcsTab.mainOutput). Minion output (mainOutput.Minion) is
-- included with a "Minion." prefix, e.g. "Minion.TotalDPS".
local function lookup(tbl, k)
	local sub = k:match("^Minion%.(.+)$")
	if sub then
		return type(tbl.Minion) == "table" and tbl.Minion[sub] or nil
	end
	return tbl[k]
end

function M.numbers(tbl, keys)
	local out = setmetatable({}, { __jsontype = "object" })
	if not tbl then
		return out
	end
	if keys then
		for _, k in ipairs(keys) do
			local v = type(k) == "string" and lookup(tbl, k) or nil
			if type(v) == "number" and finite(v) then
				out[k] = v
			end
		end
	else
		for k, v in pairs(tbl) do
			if type(k) == "string" and type(v) == "number" and finite(v) then
				out[k] = v
			end
		end
		if type(tbl.Minion) == "table" then
			for k, v in pairs(tbl.Minion) do
				if type(k) == "string" and type(v) == "number" and finite(v) then
					out["Minion." .. k] = v
				end
			end
		end
	end
	return out
end

return M
