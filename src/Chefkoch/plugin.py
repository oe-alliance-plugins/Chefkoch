from Plugins.Plugin import PluginDescriptor


def main(session, **kwargs):
	from .ui import CKMain
	session.open(CKMain)


def Plugins(**kwargs):
	return [
		PluginDescriptor(
			name="Chefkoch.de",
			description="Europas größter Anbieter für Kochrezepte",
			where=[PluginDescriptor.WHERE_PLUGINMENU],
			icon="icons/plugin.png",
			fnc=main,
		),
		PluginDescriptor(
			name="Chefkoch.de",
			description="Europas größter Anbieter für Kochrezepte",
			where=[PluginDescriptor.WHERE_EXTENSIONSMENU],
			fnc=main,
		),
	]
