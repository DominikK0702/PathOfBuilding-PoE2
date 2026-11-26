-- What-if comparisons. None of these change the loaded build.
return function(bridge)
	local U = bridge.load("edit_util")(bridge)
	bridge.edit = U
	local json = bridge.json
	local reader = bridge.reader

	local function calculator()
		bridge.recalc()
		local calcFunc = build.calcsTab:GetMiscCalculator()
		return calcFunc
	end

	reader("compare_items", function(args)
		if type(args.items) ~= "table" or #args.items == 0 then
			bridge.fail("ArgError", "items must be a non-empty list of item texts")
		end
		local slotArg = args.slot
		if slotArg ~= nil and slotArg ~= bridge.null and not build.itemsTab.slots[slotArg] then
			bridge.fail("SlotError", "unknown slot: " .. tostring(slotArg))
		end
		local calcFunc = calculator()
		local before = json.numbers(calcFunc({}))
		local rows = {}
		for index, text in ipairs(args.items) do
			local row = { index = index }
			local ok, err = pcall(function()
				local item = U.parseItem(text)
				row.name = item.name
				row.base = item.baseName
				row.slot = U.resolveSlot(slotArg, item)
				local current = build.itemsTab.items[build.itemsTab.slots[row.slot].selItemId]
				row.replaces = current and current.name or bridge.null
				row.before = before
				row.after = json.numbers(calcFunc({ repSlotName = row.slot, repItem = item }))
			end)
			if not ok then
				row.before, row.after = nil, nil
				if type(err) == "table" and err.type then
					row.error = { type = err.type, message = err.message }
				else
					row.error = { type = "LuaError", message = tostring(err) }
				end
			end
			rows[#rows + 1] = row
		end
		return rows
	end)

	reader("compare_passives", function(args)
		local addSet, addCount = U.addSet(args.add)
		local removeSet, removeCount = U.removeSet(args.remove)
		if addCount == 0 and removeCount == 0 then
			bridge.fail("ArgError", "nothing to compare: add and remove are empty or already in that state")
		end
		local calcFunc = calculator()
		local override = {}
		if addCount > 0 then override.addNodes = addSet end
		if removeCount > 0 then override.removeNodes = removeSet end
		return {
			before = json.numbers(calcFunc({})),
			after = json.numbers(calcFunc(override)),
			pathLength = addCount,
			removedCount = removeCount,
		}
	end)

	reader("compare_config", function(args)
		return U.mutateAndMeasure(function()
			U.applyConfig(args.changes)
		end)
	end)

	reader("compare_gems", function(args)
		return U.mutateAndMeasure(function()
			local change = args.change
			if type(change) == "table" and args.main ~= nil then
				change.main = args.main
			end
			U.applyGemChange(args.group, change)
		end)
	end)

	reader("node_power", function(args)
		local stat = type(args.stat) == "string" and args.stat or "CombinedDPS"
		local limit = tonumber(args.limit) or 15
		local maxPath = math.min(tonumber(args.maxPath) or 10, 20)
		local calcFunc = calculator()
		local useFullDPS = stat == "FullDPS"
		local base = calcFunc({}, useFullDPS)[stat]
		if type(base) ~= "number" then
			bridge.fail("ArgError", "unknown or non-numeric stat: " .. stat)
		end
		local wanted = { Normal = true, Notable = true, Keystone = true }
		local rows = {}
		for _, node in pairs(build.spec.nodes) do
			if not node.alloc and wanted[node.type] and not node.ascendancyName and node.dn
				and node.path and #node.path > 0 and #node.path <= maxPath then
				local set = {}
				for _, n in ipairs(node.path) do set[n] = true end
				local value = calcFunc({ addNodes = set }, useFullDPS)[stat]
				local gain = type(value) == "number" and value - base or 0
				if gain > 0 and json.finite(gain) then
					local info = bridge.nodeInfo(node)
					info.gain = gain
					info.pathLength = #node.path
					info.gainPerPoint = gain / #node.path
					rows[#rows + 1] = info
				end
			end
		end
		table.sort(rows, function(a, b)
			if a.gainPerPoint ~= b.gainPerPoint then return a.gainPerPoint > b.gainPerPoint end
			return a.id < b.id
		end)
		local out = {}
		for i = 1, math.min(limit, #rows) do out[i] = rows[i] end
		return out
	end)
end
