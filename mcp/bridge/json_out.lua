-- Helpers for turning PoB tables into JSON-safe values.
local M = {}

local function finite(v)
	return v == v and v ~= math.huge and v ~= -math.huge
end
M.finite = finite

-- Top-level finite numbers of a table (e.g. calcsTab.mainOutput).
function M.numbers(tbl, keys)
	local out = setmetatable({}, { __jsontype = "object" })
	if not tbl then
		return out
	end
	if keys then
		for _, k in ipairs(keys) do
			local v = tbl[k]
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
	end
	return out
end

return M
