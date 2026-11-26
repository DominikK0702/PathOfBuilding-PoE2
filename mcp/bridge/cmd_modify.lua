-- Commands that change the loaded build. Each returns fresh stats (for `keys`).
-- The Python side persists the build afterwards via save_xml.
return function(bridge)
	local U = bridge.edit
	local json = bridge.json

	local function result(args, extra)
		bridge.recalc()
		local keys = type(args.keys) == "table" and #args.keys > 0 and args.keys or nil
		local out = extra or {}
		out.stats = json.numbers(build.calcsTab.mainOutput, keys)
		return out
	end

	local function modifier(name, fn)
		bridge.register(name, function(args)
			return bridge.withLoadout(args.loadout, function()
				bridge.recalc()
				local extra = fn(args)
				build.modFlag = true
				return result(args, extra)
			end)
		end)
	end

	modifier("equip_item", function(args)
		local item = U.parseItem(args.item)
		local slotName = U.resolveSlot(args.slot, item)
		local itemsTab = build.itemsTab
		itemsTab:AddItem(item, true)
		itemsTab.slots[slotName]:SetSelItemId(item.id)
		itemsTab:PopulateSlots()
		build.buildFlag = true
		return { slot = slotName, name = item.name }
	end)

	modifier("unequip_item", function(args)
		local slotName = U.resolveSlot(args.slot, nil)
		build.itemsTab.slots[slotName]:SetSelItemId(0)
		build.itemsTab:PopulateSlots()
		build.buildFlag = true
		return { slot = slotName }
	end)

	modifier("set_passives", function(args)
		local spec = build.spec
		for _, id in ipairs(args.remove or {}) do
			local node = U.getNode(id)
			if node.alloc then
				spec:DeallocNode(node)
			end
		end
		for _, id in ipairs(args.add or {}) do
			local node = U.getNode(id)
			if not node.alloc then
				spec:AllocNode(node)
				if not node.alloc then
					bridge.fail("NodeError", ("node %s (%s) could not be allocated: no path from the current tree"):format(node.id, node.dn or "?"))
				end
			end
		end
		spec:BuildAllDependsAndPaths()
		spec:AddUndoState()
		build.buildFlag = true
		bridge.recalc()
		local used, ascUsed, _, _, ws1, ws2 = spec:CountAllocNodes()
		local out = build.calcsTab.mainOutput or {}
		return {
			pointsUsed = used - math.min(ws1, ws2),
			pointsMax = 99 + (build.maxWeaponSets or 0) + (out.ExtraPoints or 0),
			ascendancyPointsUsed = ascUsed,
		}
	end)

	modifier("set_gems", function(args)
		local change = args.change
		if type(change) == "table" and args.main ~= nil then
			change.main = args.main
		end
		local group = U.applyGemChange(args.group, change)
		return { group = group }
	end)

	modifier("set_main_skill", function(args)
		local group = tonumber(args.group)
		if not group or not build.skillsTab.socketGroupList[group] then
			bridge.fail("GemError", ("no skill group %s (there are %d)"):format(tostring(args.group), #build.skillsTab.socketGroupList))
		end
		local socketGroup = build.skillsTab.socketGroupList[group]
		local active = args.active_skill
		if active ~= nil and active ~= bridge.null then
			active = tonumber(active)
			local count = #(socketGroup.displaySkillList or {})
			if not active or active < 1 or active > count then
				bridge.fail("GemError", ("group %d has %d active skills; active_skill %s is out of range"):format(group, count, tostring(args.active_skill)))
			end
			socketGroup.mainActiveSkill = active
			socketGroup.mainActiveSkillCalcs = active
		end
		build.mainSocketGroup = group
		build.buildFlag = true
		return { group = group, activeSkill = socketGroup.mainActiveSkill or 1 }
	end)

	modifier("set_config", function(args)
		U.applyConfig(args.changes)
		return {}
	end)

	modifier("set_level", function(args)
		local level = tonumber(args.level)
		if not level or level < 1 or level > 100 or level % 1 ~= 0 then
			bridge.fail("ArgError", "level must be an integer from 1 to 100")
		end
		build.characterLevel = level
		build.characterLevelAutoMode = false
		build.controls.characterLevel:SetText(tostring(level))
		build.configTab:BuildModList()
		build.buildFlag = true
		return { level = level }
	end)
end
