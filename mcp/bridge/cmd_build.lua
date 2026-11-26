-- Build lifecycle and loadout commands.
return function(bridge)
	bridge.register("ping", function()
		return "pong"
	end)

	bridge.register("new_build", function()
		newBuild()
		return true
	end)

	bridge.register("load_xml", function(args)
		if type(args.xml) ~= "string" or args.xml == "" then
			bridge.fail("ArgError", "xml must be a non-empty string")
		end
		loadBuildFromXML(args.xml, args.name or "")
		if not build.calcsTab or not build.calcsTab.mainOutput then
			bridge.fail("BuildError", "build could not be loaded")
		end
		return true
	end)

	bridge.register("save_xml", function()
		local xml = build:SaveDB("code")
		if type(xml) ~= "string" then
			bridge.fail("BuildError", "SaveDB did not return XML")
		end
		return xml
	end)

	bridge.register("list_loadouts", function()
		return bridge.listLoadouts()
	end)

	bridge.register("set_loadout", function(args)
		bridge.setLoadout(args.loadout or args.name)
		return true
	end)
end
