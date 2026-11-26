-- Shared validation and editing helpers for compare and modify commands.
return function(bridge)
	local U = {}

	local function firstLines(text, n)
		local lines = {}
		for line in (text .. "\n"):gmatch("([^\n]*)\n") do
			if line:match("%S") then
				lines[#lines + 1] = line
				if #lines >= n then break end
			end
		end
		return table.concat(lines, " / ")
	end

	-- Parses item text (PoB format or in-game Ctrl+C copy). Raises ItemError.
	function U.parseItem(text)
		if type(text) ~= "string" or not text:match("%S") then
			bridge.fail("ItemError", "item text must be a non-empty string")
		end
		text = text:gsub("\r\n", "\n")
		local ok, item = pcall(function() return new("Item"):Item(text) end)
		if not ok then
			bridge.fail("ItemError", "could not parse item (" .. tostring(item) .. "): " .. firstLines(text, 4))
		end
		if not item.base then
			bridge.fail("ItemError", "unknown item base: " .. firstLines(text, 4))
		end
		return item
	end

	-- Resolves the slot for an item; validates that the item fits. Raises SlotError.
	function U.resolveSlot(slotName, item)
		local itemsTab = build.itemsTab
		if slotName == nil or slotName == bridge.null then
			slotName = item and item:GetPrimarySlot()
		end
		if type(slotName) ~= "string" or not itemsTab.slots[slotName] then
			bridge.fail("SlotError", "unknown slot: " .. tostring(slotName))
		end
		if item and not itemsTab:IsItemValidForSlot(item, slotName) then
			bridge.fail("SlotError", ("%s (%s) cannot be equipped in %s"):format(item.name or "item", item.baseName or "?", slotName))
		end
		return slotName
	end

	function U.getNode(id)
		local node = build.spec.nodes[tonumber(id) or -1]
		if not node then
			bridge.fail("NodeError", "unknown passive node id: " .. tostring(id))
		end
		return node
	end

	-- Set of nodes needed to allocate the given ids (each node plus its path).
	function U.addSet(ids)
		local set, count = {}, 0
		for _, id in ipairs(ids or {}) do
			local node = U.getNode(id)
			if not node.alloc then
				local path = node.path or { node }
				if #path == 0 then
					bridge.fail("NodeError", ("node %s (%s) is not reachable from the current tree"):format(node.id, node.dn or "?"))
				end
				for _, n in ipairs(path) do
					if not set[n] then
						set[n] = true
						count = count + 1
					end
				end
			end
		end
		return set, count
	end

	-- Set of nodes removed when deallocating the given ids (each node plus nodes depending on it).
	function U.removeSet(ids)
		local set, count = {}, 0
		for _, id in ipairs(ids or {}) do
			local node = U.getNode(id)
			if node.alloc then
				for _, n in ipairs(node.depends or { node }) do
					if not set[n] then
						set[n] = true
						count = count + 1
					end
				end
			end
		end
		return set, count
	end

	-- Applies {op, gem, with, value} to a socket group. Group index #list+1 with op "add" creates a group.
	function U.applyGemChange(groupIndex, change)
		local skillsTab = build.skillsTab
		local list = skillsTab.socketGroupList
		groupIndex = tonumber(groupIndex)
		if type(change) ~= "table" or type(change.op) ~= "string" then
			bridge.fail("GemError", "change must be an object with an 'op'")
		end
		local op = change.op
		local group = groupIndex and list[groupIndex]
		if not group then
			if op == "add" and groupIndex == #list + 1 then
				group = { label = "", enabled = true, set1 = true, set2 = true, gemList = {}, mainActiveSkill = 1, mainActiveSkillCalcs = 1 }
				list[groupIndex] = group
			else
				bridge.fail("GemError", ("no skill group %s (there are %d; use %d with op 'add' for a new group)"):format(tostring(groupIndex), #list, #list + 1))
			end
		end
		local function findGem(name)
			if type(name) ~= "string" then
				bridge.fail("GemError", "gem name required")
			end
			local lower = name:lower()
			for i, gem in ipairs(group.gemList) do
				if (gem.nameSpec or ""):lower() == lower then
					return gem, i
				end
			end
			bridge.fail("GemError", ("gem '%s' not in group %d"):format(name, groupIndex))
		end
		local newGem
		if op == "add" then
			if type(change.gem) ~= "string" or not change.gem:match("%S") then
				bridge.fail("GemError", "gem name required")
			end
			newGem = { nameSpec = change.gem, level = tonumber(change.value) or 1, new = not tonumber(change.value), quality = 0, enabled = true }
			table.insert(group.gemList, newGem)
		elseif op == "remove" then
			local _, i = findGem(change.gem)
			table.remove(group.gemList, i)
		elseif op == "replace" then
			local _, i = findGem(change.gem)
			if type(change.with) ~= "string" then
				bridge.fail("GemError", "'with' gem name required")
			end
			newGem = { nameSpec = change.with, level = tonumber(change.value) or 1, new = not tonumber(change.value), quality = 0, enabled = true }
			group.gemList[i] = newGem
		elseif op == "level" or op == "quality" then
			local gem = findGem(change.gem)
			local v = tonumber(change.value)
			if not v then
				bridge.fail("GemError", "numeric 'value' required")
			end
			gem[op] = v
		elseif op == "enable" or op == "disable" then
			findGem(change.gem).enabled = (op == "enable")
		else
			bridge.fail("GemError", "unknown op: " .. op .. " (add, remove, replace, level, quality, enable, disable)")
		end
		skillsTab:ProcessSocketGroup(group)
		if newGem and not newGem.gemData then
			bridge.fail("GemError", ("unknown gem '%s'%s"):format(newGem.nameSpec, newGem.errMsg and (" (" .. bridge.stripColors(newGem.errMsg) .. ")") or ""))
		end
		if change.main then
			build.mainSocketGroup = groupIndex
		end
		build.buildFlag = true
		return groupIndex
	end

	-- Validates and applies config changes {var = value}.
	function U.applyConfig(changes)
		if type(changes) ~= "table" or next(changes) == nil then
			bridge.fail("ConfigError", "changes must be a non-empty object")
		end
		local configTab = build.configTab
		for var, value in pairs(changes) do
			local varData = bridge.configVars[var]
			if not varData then
				bridge.fail("ConfigError", "unknown config option: " .. tostring(var) .. " (use config_options to search)")
			end
			local t = varData.type
			if t == "check" then
				if type(value) ~= "boolean" then
					bridge.fail("ConfigError", var .. " expects true/false")
				end
			elseif t == "count" or t == "integer" or t == "countAllowZero" or t == "float" then
				if type(value) ~= "number" then
					bridge.fail("ConfigError", var .. " expects a number")
				end
			elseif t == "list" then
				local found = false
				for _, entry in ipairs(varData.list or {}) do
					if entry.val == value then found = true break end
				end
				if not found then
					bridge.fail("ConfigError", var .. " expects one of its list values (see config_options)")
				end
			end
		end
		for var, value in pairs(changes) do
			configTab.input[var] = value
		end
		configTab:BuildModList()
		build.buildFlag = true
	end

	-- Runs mutate(), returns {before, after} numbers and restores skills/config/items/tree.
	function U.mutateAndMeasure(mutate, keys)
		bridge.recalc()
		local before = bridge.json.numbers(build.calcsTab.mainOutput, keys)
		local skillsState = build.skillsTab:CreateUndoState()
		local configState = build.configTab:CreateUndoState()
		local mainSocketGroup = build.mainSocketGroup
		local ok, err = pcall(function()
			mutate()
			bridge.recalc()
		end)
		local after = ok and bridge.json.numbers(build.calcsTab.mainOutput, keys) or nil
		build.skillsTab:RestoreUndoState(skillsState)
		for _, group in ipairs(build.skillsTab.socketGroupList) do
			build.skillsTab:ProcessSocketGroup(group)
		end
		build.mainSocketGroup = mainSocketGroup
		build.configTab:RestoreUndoState(configState)
		build.configTab:BuildModList()
		build.buildFlag = true
		bridge.recalc()
		if not ok then
			error(err, 0)
		end
		return { before = before, after = after }
	end

	return U
end
