-- Read-only commands. All accept an optional `loadout` name.
return function(bridge)
	local json = bridge.json

	local function stripColors(s)
		if type(s) ~= "string" then
			return s
		end
		return (s:gsub("%^x%x%x%x%x%x%x", ""):gsub("%^%d", ""))
	end
	bridge.stripColors = stripColors

	local function nodeKind(node)
		if node.ascendancyName then
			return "Ascendancy"
		elseif node.type == "Socket" then
			return "Jewel"
		end
		return node.type
	end

	local function nodeInfo(node)
		local stats = {}
		for _, line in ipairs(node.sd or {}) do
			stats[#stats + 1] = stripColors(line)
		end
		return { id = node.id, name = node.dn, type = nodeKind(node), stats = stats }
	end
	bridge.nodeInfo = nodeInfo

	-- Registers a read command running inside the requested loadout.
	local function reader(name, fn)
		bridge.register(name, function(args)
			return bridge.withLoadout(args.loadout, function()
				bridge.recalc()
				return fn(args)
			end)
		end)
	end
	bridge.reader = reader

	reader("stats", function(args)
		local keys = type(args.keys) == "table" and #args.keys > 0 and args.keys or nil
		return json.numbers(build.calcsTab.mainOutput, keys)
	end)

	local function activeSkillNames(group)
		local names = {}
		for _, skill in ipairs(group.displaySkillList or {}) do
			names[#names + 1] = skill.activeEffect and skill.activeEffect.grantedEffect.name or "?"
		end
		return names
	end
	bridge.activeSkillNames = activeSkillNames

	local function mainSkillLabel()
		local group = build.skillsTab.socketGroupList[build.mainSocketGroup]
		if not group then
			return bridge.null
		end
		local names = activeSkillNames(group)
		return names[group.mainActiveSkill or 1] or stripColors(group.displayLabel or group.label) or bridge.null
	end

	reader("summary", function()
		local used, ascUsed, secondaryAscUsed, _, ws1, ws2 = build.spec:CountAllocNodes()
		local out = build.calcsTab.mainOutput or {}
		return {
			name = build.buildName,
			class = build.spec.curClassName,
			ascendancy = build.spec.curAscendClassName ~= "None" and build.spec.curAscendClassName or bridge.null,
			level = build.characterLevel,
			mainSkill = mainSkillLabel(),
			mainSkillIndex = build.mainSocketGroup,
			loadouts = bridge.listLoadouts(),
			pointsUsed = used - math.min(ws1, ws2),
			pointsMax = 99 + (build.maxWeaponSets or 0) + (out.ExtraPoints or 0),
			ascendancyPointsUsed = ascUsed,
			secondaryAscendancyPointsUsed = secondaryAscUsed,
			weaponSet1Points = ws1,
			weaponSet2Points = ws2,
		}
	end)

	reader("items", function()
		local list = {}
		for _, slot in ipairs(build.itemsTab.orderedSlots) do
			local item = slot.selItemId and slot.selItemId ~= 0 and build.itemsTab.items[slot.selItemId]
			if item and not slot.inactive then
				list[#list + 1] = {
					slot = slot.slotName,
					name = item.name,
					base = item.baseName,
					rarity = item.rarity,
					raw = item:BuildRaw(),
				}
			end
		end
		return list
	end)

	reader("skills", function()
		local groups = {}
		for index, group in ipairs(build.skillsTab.socketGroupList) do
			local gems = {}
			for _, gem in ipairs(group.gemList or {}) do
				local grantedEffect = gem.gemData and gem.gemData.grantedEffect
				gems[#gems + 1] = {
					name = gem.nameSpec,
					level = gem.level,
					quality = gem.quality,
					enabled = gem.enabled ~= false,
					support = grantedEffect and grantedEffect.support or false,
				}
			end
			groups[#groups + 1] = {
				index = index,
				label = stripColors(group.displayLabel or group.label),
				enabled = group.enabled ~= false,
				slot = group.slot,
				gems = gems,
				activeSkills = activeSkillNames(group),
				mainActiveSkill = group.mainActiveSkill or 1,
			}
		end
		return { groups = groups, mainIndex = build.mainSocketGroup }
	end)

	reader("passives", function()
		local allocated, keystones, notables = {}, {}, {}
		for _, node in pairs(build.spec.allocNodes) do
			if node.type ~= "ClassStart" and node.type ~= "AscendClassStart" then
				local info = nodeInfo(node)
				allocated[#allocated + 1] = info
				if node.type == "Keystone" then
					keystones[#keystones + 1] = node.dn
				elseif node.type == "Notable" then
					notables[#notables + 1] = node.dn
				end
			end
		end
		table.sort(allocated, function(a, b) return a.id < b.id end)
		table.sort(keystones)
		table.sort(notables)
		return { allocated = allocated, keystones = keystones, notables = notables }
	end)

	local varList = require("Modules.ConfigOptions")
	local varByName = {}
	for _, varData in ipairs(varList) do
		if varData.var then
			varByName[varData.var] = varData
		end
	end
	bridge.configVars = varByName

	reader("config", function()
		local configTab = build.configTab
		local out = bridge.object()
		for var, value in pairs(configTab.input) do
			local varData = varByName[var]
			if varData and value ~= configTab:GetDefaultState(var, type(value)) then
				out[var] = value
			end
		end
		return out
	end)

	reader("config_options", function(args)
		local query = type(args.query) == "string" and args.query:lower() or nil
		local out = {}
		for _, varData in ipairs(varList) do
			if varData.var and varData.type ~= "text" then
				local label = stripColors(varData.label or varData.var)
				if not query or label:lower():find(query, 1, true) or varData.var:lower():find(query, 1, true) then
					local entry = { var = varData.var, type = varData.type, label = label }
					if varData.list then
						entry.values = {}
						for _, v in ipairs(varData.list) do
							entry.values[#entry.values + 1] = { val = v.val, label = stripColors(v.label) }
						end
					end
					out[#out + 1] = entry
				end
			end
		end
		return out
	end)

	reader("search_passives", function(args)
		local query = type(args.query) == "string" and args.query:lower() or ""
		if query == "" then
			bridge.fail("ArgError", "query must be a non-empty string")
		end
		local limit = tonumber(args.limit) or 20
		local hits = {}
		for id, node in pairs(build.spec.nodes) do
			if node.dn and node.type ~= "ClassStart" and node.type ~= "AscendClassStart" and node.type ~= "OnlyImage" then
				local match = node.dn:lower():find(query, 1, true)
				if not match then
					for _, line in ipairs(node.sd or {}) do
						if line:lower():find(query, 1, true) then
							match = true
							break
						end
					end
				end
				if match then
					local info = nodeInfo(node)
					info.allocated = node.alloc and true or false
					info.pathLength = node.pathDist
					hits[#hits + 1] = info
				end
			end
		end
		-- Notables and keystones first, then closer nodes.
		local rank = { Keystone = 0, Notable = 1 }
		table.sort(hits, function(a, b)
			local ra, rb = rank[a.type] or 2, rank[b.type] or 2
			if ra ~= rb then return ra < rb end
			local pa, pb = a.pathLength or 1e9, b.pathLength or 1e9
			if pa ~= pb then return pa < pb end
			return a.id < b.id
		end)
		local out = {}
		for i = 1, math.min(limit, #hits) do
			out[i] = hits[i]
		end
		return out
	end)
end
