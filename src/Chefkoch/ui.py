########################################################################################################
# Chefkoch.de - Python2 version by Kashmir @IHAD († 06.11.2018)                                        #
# Python3 version (2021-2026) by Mr.Servo @OpenA.TV, jbleyel @OpenA.TV - skinned by stein17 @OpenA.TV  #
# -----------------------------------------------------------------------------------------------------#
# This plugin is licensed under the GNU version 3.0 <https://www.gnu.org/licenses/gpl-3.0.en.html>.    #
# This plugin is NOT free software. It is open source, you are allowed to modify it (if you keep       #
# the license), but it may not be commercially distributed. Advertise with this plugin is not allowed. #
# For other uses, permission from the authors is necessary.                                            #
########################################################################################################

# PYTHON IMPORTS
from atexit import register
from base64 import b64encode, b64decode
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.image import MIMEImage
from operator import itemgetter
from os import replace, remove, makedirs
from os.path import join, exists
from PIL import Image
from requests import get, exceptions
from secrets import choice
from ssl import create_default_context
from smtplib import SMTP, SMTP_SSL, SMTPAuthenticationError, SMTPConnectError, SMTPException
from hashlib import sha256
from shutil import copy, rmtree
from tempfile import mkdtemp
from threading import RLock
from time import strftime
from twisted.internet.reactor import callFromThread, callInThread

# ENIGMA IMPORTS
from enigma import eServiceReference, eTimer, getDesktop, loadPNG
from Components.ActionMap import ActionMap, NumberActionMap
from Components.config import config, ConfigSubsection, ConfigInteger, ConfigPassword, ConfigSelection, ConfigText, ConfigYesNo
from Components.Pixmap import Pixmap
from Components.ScrollLabel import ScrollLabel
from Components.ProgressBar import ProgressBar
from Components.Sources.List import List
from Components.Sources.StaticText import StaticText
from Screens.ChannelSelection import ChannelSelection
from Screens.ChoiceBox import ChoiceBox
from Screens.InfoBar import MoviePlayer
from Screens.MessageBox import MessageBox
from Screens.Screen import Screen
from Screens.Setup import Setup
from Screens.VirtualKeyBoard import VirtualKeyBoard
from Tools.Directories import fileExists, resolveFilename, SCOPE_PLUGINS, SCOPE_CONFIG

# PLUGIN IMPORTS
from . import __version__


class CKPassword(ConfigPassword):
	def __init__(self, default="", fixed_size=False, visible_width=False):
		super().__init__(default=default, fixed_size=fixed_size, visible_width=visible_width)

	def load(self):
		super().load()
		if self.saved_value:
			try:
				self.value = b64decode(self.saved_value.encode("ascii")).decode("utf-8")
			except ValueError:
				pass
		self.loadValue = self.value

	def isChanged(self):
		saved_value = self.saved_value
		if saved_value:
			try:
				saved_value = b64decode(saved_value.encode("ascii")).decode("utf-8")
			except ValueError:
				pass
		return self.value != saved_value

	def save(self):
		value = self.value
		if value != self.loadValue:
			encoded_value = b64encode(value.encode("utf-8")).decode("ascii")
			self.value = encoded_value
			try:
				super().save()
			finally:
				self.value = value
			self.loadValue = value


# orderBy-Codes: 0= unbekannt, 1= = unbekannt, 2= unbekannt, 3= rating, 4= unbekannt, 5= unbekannt, 6= createdAt, 7= isPremium, 8= unbekannt
# nicht unterstüzte orderBy-Queries: numVotes, preparationTime
config.plugins.chefkoch = ConfigSubsection()
config.plugins.chefkoch.bigfontsize = ConfigYesNo(default=False)
config.plugins.chefkoch.maxrecipes = ConfigSelection(default=100, choices=[10, 20, 50, 100, 200, 500, 1000])
config.plugins.chefkoch.maxcomments = ConfigSelection(default=100, choices=[10, 20, 50, 100, 200, 500])
config.plugins.chefkoch.maxpictures = ConfigSelection(default=20, choices=[10, 20, 50, 100])
config.plugins.chefkoch.mail = ConfigYesNo(default=False)
config.plugins.chefkoch.mailfrom = ConfigText(default="", fixed_size=False)
config.plugins.chefkoch.mailto = ConfigText(default="", fixed_size=False)
config.plugins.chefkoch.login = ConfigText(default="", fixed_size=False)
config.plugins.chefkoch.password = ConfigPassword(default="", fixed_size=False)
config.plugins.chefkoch.password = CKPassword(default="", fixed_size=False)
config.plugins.chefkoch.server = ConfigText(default="", fixed_size=False)
config.plugins.chefkoch.port = ConfigInteger(587, (0, 99999))
config.plugins.chefkoch.starttls = ConfigYesNo(default=True)
config.plugins.chefkoch.debuglog = ConfigYesNo(default=False)
config.plugins.chefkoch.logtofile = ConfigYesNo(default=False)

FAVORITE_LOCK = RLock()


class CKGlobals:
	AGENT = choice([
			"Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.10 Safari/605.1.1",
			"Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/113.0.0.0 Safari/537.3,"
			"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.3",
			"Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:136.0) Gecko/20100101 Firefox/136.",
			"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.3",
			"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36 Edg/134.0.0.",
			"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/132.0.0.0 Safari/537.36 OPR/117.0.0."
			])
	MODULE_NAME = __name__.split(".")[-2]
	RELEASE = f"v{__version__}"
	LINES_PER_PAGE = 8
	PLACE_HOLDER = "{iconspath}"
	NO_RATING = "(ohne Bewertung)"
	NEW_SEARCH = ">>> Neue Suche <<<"
	TO_FAVORITES = "Rezept zu Favoriten"
	TEMP_DIR = mkdtemp(prefix="Chefkoch-")
	register(rmtree, TEMP_DIR, ignore_errors=True)
	EMAIL_PIC_FILE = join(TEMP_DIR, "emailpic.jpg")
	WEB_BASEURL = bytes.fromhex("68747470733A2F2F7777772E636865666B6F63682E6465E"[:-1]).decode()
	API_BASEURL = bytes.fromhex("68747470733A2F2F6170692E636865666B6F63682E64652F76322FA"[:-1]).decode()
	PIC_BASEURL = bytes.fromhex("68747470733A2F2F696D672E636865666B6F63682D63646E2E64652F72657A657074652FF"[:-1]).decode()
	NO_PIC_URL = bytes.fromhex("68747470733A2F2F696D672E636865666B6F63682D63646E2E64652F696D672F64656661756C742F6C61796F75742F7265636970652D6E6F706963747572652E6A70670"[:-1]).decode()
	PLUGIN_PATH = resolveFilename(SCOPE_PLUGINS, "Extensions/Chefkoch/")  # e.g. /usr/lib/enigma2/python/Plugins/Extensions/Chefkoch/
	ICONS_PATH = join(PLUGIN_PATH, "icons")
	CONFIG_PATH = resolveFilename(SCOPE_CONFIG, "Chefkoch/")  # e.g. /etc/enigma2/Chefkoch/
	VKAT_DB = join(CONFIG_PATH, "VKATdb")
	FAVORITES = join(CONFIG_PATH, "favoriten")
	SEARCHES = join(CONFIG_PATH, "suchen")
	if (curr_res := getDesktop(0).size().width()) > 2500:
		RESOLUTION = "WQHD"
	elif curr_res > 1300:
		RESOLUTION = "FHD"
	else:
		RESOLUTION = "HD"


ckglobals = CKGlobals


class AllScreen(Screen):
	def prepare_paths(self):
		try:
			if not exists(ckglobals.CONFIG_PATH):
				makedirs(ckglobals.CONFIG_PATH)
			source = join(ckglobals.PLUGIN_PATH, "db/", "VKATdb")
			if not exists(ckglobals.VKAT_DB) and exists(source):
				copy(source, ckglobals.VKAT_DB)
			for filename in ["favoriten", "suchen"]:  # DEPRECATED: frühere Versionen legten diese Dateien im Plugin-Ordner ab
				source = join(ckglobals.PLUGIN_PATH, "db/", filename)
				destination = join(ckglobals.CONFIG_PATH, filename)
				if not exists(destination) and exists(source):
					copy(source, destination)  # kopiere Datei aus früherem Ordner (falsch) in den Config-Ordner (richtig)
					remove(source)  # lösche an alter (falscher) Stelle
		except OSError as error:
			self.ck_log(f"[{ckglobals.MODULE_NAME}] Error preparing paths: {error}")

	def get_api_data(self, apiurl, params=None):
		url = f"{ckglobals.API_BASEURL}{apiurl}"
		headers = {"User-Agent": ckglobals.AGENT, "Accept": "application/json"}
		try:
			response = get(url=url, params=params, headers=headers, timeout=(3.05, 6))
			response.raise_for_status()
			return response.json(), None
		except exceptions.RequestException as error:
			return {}, error

	def add_favorite(self, title, ident):
		with FAVORITE_LOCK:
			try:
				with open(ckglobals.FAVORITES, "a", encoding="utf-8") as f:
					f.write(f"{title}:::{ident}\n")
			except OSError as error:
				self.ck_log(f"Favorit konnte nicht gespeichert werden: {error}")

	def ck_log(self, info, debug=False):
		if debug and not config.plugins.chefkoch.debuglog.value:
			return
		if config.plugins.chefkoch.logtofile.value:
			try:
				with open("/home/root/logs/chefkoch.log", "a", encoding="utf-8") as f:
					f.write(f'{strftime("%H:%M:%S")} {info}\r\n')
			except OSError as error:
				print(f"[{ckglobals.MODULE_NAME}] Error writing Logfile: {error}")
		else:
			print(f"[{ckglobals.MODULE_NAME}] {info}")

	def pic_download(self, url, index=None, generation=None):
		headers = {"User-Agent": ckglobals.AGENT, "Accept": "application/json"}
		try:
			response = get(url, headers=headers, timeout=(3.05, 6))
			response.raise_for_status()
		except exceptions.RequestException as error:
			self.pic_download_error(error)
		else:
			filename = sha256(url.encode()).hexdigest()
			picfile = join(ckglobals.TEMP_DIR, f"chefkoch-{filename}.jpg")
			try:
				with open(picfile, "wb") as f:
					f.write(response.content)
			except OSError as error:
				self.ck_log(f"Error writing picture '{picfile}': {error}")
			else:
				callFromThread(self.display_downloaded_pic, picfile, index, generation)

	def pic_download_error(self, error):
		self.ck_log(f"Error downloading picture: {error}")

	def display_downloaded_pic(self, picfile, index=None, generation=None):
		if index is None:
			if generation is not None and generation != getattr(self, "image_generation", None):
				return
			self.pic_file = picfile
			self.show_pic()
		elif generation == getattr(self, "preview_generation", None):
			self[f"pic{index}"].instance.setPixmapFromFile(picfile)
			self[f"pic{index}"].show()

	def show_pic(self, picfile=None):
		picfile = picfile or getattr(self, "pic_file", "")
		if exists(picfile):
			self["picture"].instance.setPixmapFromFile(picfile)
			self["picture"].show()

	def open_video_result(self, result):
		if videourl := result.get("video_targetvideo_url"):
			sref = eServiceReference(4097, 0, videourl)
			videotitle = result.get("video_title", "")
			description = result.get("video_description", "")
			sref.setName(f"{videotitle} - {description}" if len(f"{videotitle} - {description}") < 30 else videotitle)
			try:
				self.session.open(MoviePlayer, sref, fromMovieSelection=False)
			except TypeError:
				self.session.open(MoviePlayer, sref)

	def to_float_or_zero(self, string):
		try:
			return float(string)
		except (TypeError, ValueError):
			return 0.0


class CKOverview(AllScreen):
	skin = """
		<screen name="CKOverview" position="center,center" size="1280,720" resolution="1280,720" title="lade Daten, bitte warten..." flags="wfNoBorder" backgroundColor="background">
			<widget source="Title" render="Label" position="center,0" size="870,60" font="Regular; 24" transparent="1" foregroundColor="#336f3d" backgroundColor="white" halign="center" valign="center" zPosition="3" />
			<eLabel position="0,0" size="1280,62" backgroundColor="#00FFFFFF,#00EEF6EF,#00DCEBDC,vertical" zPosition="0" />
			<eLabel position="0,60" size="1280,2" backgroundColor="#003B8047" zPosition="1" />
			<ePixmap position="0,0" size="80,60" pixmap="{iconspath}/chefkoch.png" scaleFlags="scale" alphatest="blend" zPosition="1" />
			<eLabel position="0,0" size="1280,720" backgroundColor="#35101E13,#45101A12,#35080F09,vertical" zPosition="-10" transparent="0" />
			<widget render="Label" source="global.CurrentTime" position="1112,0" size="120,30" font="Regular;26" foregroundColor="#697279" backgroundColor="white" halign="center" valign="center" zPosition="2">
				<convert type="ClockToText">Format:%H:%M:%S</convert>
			</widget>
			<widget source="release" render="Label" position="42,20" size="45,20" font="Regular; 14" foregroundColor="#697279" backgroundColor="white" halign="left" valign="center" transparent="1" zPosition="2" />
			<widget source="menu" render="Listbox" position="40,74" size="1064,600" itemCornerRadiusSelected="5" itemGradientSelected="#00285532,#00458C51,#00285532,vertical" enableWrapAround="1" foregroundColor="white" foregroundColorSelected="white" backgroundColor="black" scrollbarMode="showAlways" scrollbarBorderWidth="1" scrollbarWidth="10" scrollbarForegroundColor="#b5d7bb" scrollbarBorderColor="#336F3D" zPosition="1" transparent="1">
				<convert type="TemplatedMultiContent">{"template": [
					MultiContentEntryText(pos=(14,6), size=(76,26), font=2, flags=RT_HALIGN_CENTER|RT_VALIGN_CENTER, backcolor="#3B8047", backcolor_sel="#EFA13F", color="#FFFFFF", color_sel="#FFFFFF", text=5), # time
					MultiContentEntryPixmapAlphaBlend(pos=(14,34), size=(76,16), flags=BT_SCALE, png=2), # stars
					MultiContentEntryText(pos=(14,52), size=(76,20), font=1, flags=RT_HALIGN_CENTER|RT_VALIGN_CENTER, color="#FFFFFF", color_sel="#FFFFFF", text=3), # count
					MultiContentEntryText(pos=(110,0), size=(954,28), font=0, flags=RT_HALIGN_LEFT|RT_VALIGN_TOP|RT_ELLIPSIS, textBWidth=1, textBColor="#00152E19", text=1), # title
					MultiContentEntryText(pos=(110,24), size=(954,50), font=2, flags=RT_HALIGN_LEFT|RT_VALIGN_TOP|RT_WRAP, color="#A5A5A5", color_sel="#D3D3D3", textBWidth=1, textBColor="#00152E19", text=4) # subtitle
					],
					"fonts": [gFont("Regular",22),gFont("Regular",18),gFont("Regular",20)],
					"itemHeight":75
					}
				</convert>
			</widget>
			<widget name="vid0" position="1146,88" size="50,50" pixmap="{iconspath}/videoicon.png" scaleFlags="scale" alphatest="blend" zPosition="1" />
			<widget name="vid1" position="1146,162" size="50,50" pixmap="{iconspath}/videoicon.png" scaleFlags="scale" alphatest="blend" zPosition="1" />
			<widget name="vid2" position="1146,238" size="50,50" pixmap="{iconspath}/videoicon.png" scaleFlags="scale" alphatest="blend" zPosition="1" />
			<widget name="vid3" position="1146,312" size="50,50" pixmap="{iconspath}/videoicon.png" scaleFlags="scale" alphatest="blend" zPosition="1" />
			<widget name="vid4" position="1146,388" size="50,50" pixmap="{iconspath}/videoicon.png" scaleFlags="scale" alphatest="blend" zPosition="1" />
			<widget name="vid5" position="1146,462" size="50,50" pixmap="{iconspath}/videoicon.png" scaleFlags="scale" alphatest="blend" zPosition="1" />
			<widget name="vid6" position="1146,538" size="50,50" pixmap="{iconspath}/videoicon.png" scaleFlags="scale" alphatest="blend" zPosition="1" />
			<widget name="vid7" position="1146,612" size="50,50" pixmap="{iconspath}/videoicon.png" scaleFlags="scale" alphatest="blend" zPosition="1" />
			<widget name="pic0" position="1114,74" size="112,74" scaleFlags="centerScaled" alphatest="blend" zPosition="1" />
			<widget name="pic1" position="1114,150" size="112,74" scaleFlags="centerScaled" alphatest="blend" zPosition="1" />
			<widget name="pic2" position="1114,224" size="112,74" scaleFlags="centerScaled" alphatest="blend" zPosition="1" />
			<widget name="pic3" position="1114,300" size="112,74" scaleFlags="centerScaled" alphatest="blend" zPosition="1" />
			<widget name="pic4" position="1114,374" size="112,74" scaleFlags="centerScaled" alphatest="blend" zPosition="1" />
			<widget name="pic5" position="1114,450" size="112,74" scaleFlags="centerScaled" alphatest="blend" zPosition="1" />
			<widget name="pic6" position="1114,524" size="112,74" scaleFlags="centerScaled" alphatest="blend" zPosition="1" />
			<widget name="pic7" position="1114,600" size="112,74" scaleFlags="centerScaled" alphatest="blend" zPosition="1" />
			<widget source="pageinfo" render="Label" position="1112,36" size="120,20" font="Regular; 16" foregroundColor="white" backgroundColor="#336f3d" halign="center" transparent="0" zPosition="2" />
			<widget source="label_rezeptnr" render="Label" position="center,40" size="870,20" font="Regular; 14" foregroundColor="#697279" backgroundColor="white" halign="center" valign="center" transparent="1" zPosition="2" />
			<widget source="button_red" render="Label" position="4,686" size="8,30" backgroundColor="#00821c17,#00fe0000,vertical" zPosition="2" />
			<widget source="label_red" render="Label" position="24,690" size="180,24" font="Regular;18" foregroundColor="white" backgroundColor="background" halign="left" transparent="1" zPosition="2" />
			<widget source="button_green" render="Label" position="214,686" size="8,30" backgroundColor="#00006600,#0024a424,vertical" zPosition="2" />
			<widget source="label_green" render="Label" position="234,690" size="300,24" font="Regular;18" foregroundColor="white" backgroundColor="background" halign="left" transparent="1" zPosition="2" />
			<widget source="button_yellow" render="Label" position="544,686" size="8,30" backgroundColor="#007a6213,#00e6c619,vertical" zPosition="2" />
			<widget source="label_yellow" render="Label" position="564,690" size="240,24" font="Regular;18" foregroundColor="white" backgroundColor="background" halign="left" transparent="1" zPosition="2" />
			<widget name="button_ok" position="992,686" size="30,30" pixmap="{iconspath}/ok.png" scaleFlags="scale" alphatest="blend" zPosition="1" />
			<widget source="label_ok" render="Label" position="1030,690" size="180,24" font="Regular;18" foregroundColor="white" backgroundColor="background" halign="left" transparent="1" zPosition="2" />
			<eLabel position="0,680" size="1280,1" backgroundColor="#3B8047" zPosition="5" />
		</screen>"""

	def __init__(self, session, query, titel, sort=0):
		self.skin = self.skin.replace(ckglobals.PLACE_HOLDER, ckglobals.ICONS_PATH)
		Screen.__init__(self, session, self.skin)
		self.session = session
		self.query = query
		self.titel = titel
		self.sort = sort
		self.len = 0
		self.max_page = 0
		self.curr_item = 0
		self.video_count = 0
		self.kochentries = []
		self.preview_page = -1
		self.preview_generation = 0
		self.grps = []
		self.picurllist = []
		self.titellist = []
		self.videolist = []
		self.sortname = ["{keine}", "Anzahl Bewertungen", "Anzahl Sterne", "mit Video", "Erstelldatum"]
		for index in range(ckglobals.LINES_PER_PAGE):
			self[f"pic{index}"] = Pixmap()
			self[f"vid{index}"] = Pixmap()
		self["menu"] = List()
		self["menu"].onSelectionChanged.append(self.menu_selection_changed)
		for name in ("button_red", "button_green", "button_yellow"):
			self[name] = StaticText(" ")
		self["label_red"] = StaticText(ckglobals.TO_FAVORITES)
		self["label_green"] = StaticText()
		self["label_yellow"] = StaticText("Suche")
		for name in ("label_rezeptnr", "pageinfo"):
			self[name] = StaticText()
		self["label_ok"] = StaticText("zum Rezept")
		self["button_ok"] = Pixmap()
		self["release"] = StaticText(ckglobals.RELEASE)
		self["NumberActions"] = NumberActionMap(
			[
				"NumberActions",
				"OkCancelActions",
				"ColorActions",
				"ChannelSelectBaseActions",
				"ButtonSetupActions",
			],
			{
				"ok": self.ok,
				"cancel": self.exit,
				"play": self.play_video,
				"playpause": self.play_video,
				"nextBouquet": self.next_page,
				"prevBouquet": self.prev_page,
				"red": self.red,
				"yellow": self.yellow,
				"green": self.green,
				"0": self.goto_page,
				"1": self.goto_page,
				"2": self.goto_page,
				"3": self.goto_page,
				"4": self.goto_page,
				"5": self.goto_page,
				"6": self.goto_page,
				"7": self.goto_page,
				"8": self.goto_page,
				"9": self.goto_page,
			},
			-1,
		)
		self.onLayoutFinish.append(self.on_layout_finished)

	def on_layout_finished(self):
		self.show_rlist()
		callInThread(self.fill_rlist)

	def open_recipe(self, index):
		group = self.grps[index]
		self.session.open(CKDetailView, group.get("id", ""), group.get("title", ""), group.get("rating", ""), group.get("numVotes", ""))

	def fill_rlist(self):  # fülle die Rezeptliste
		self.grps = self.get_grps()
		callFromThread(self.apply_rlist)

	def apply_rlist(self):
		len_grps = len(self.grps)
		self.max_page = (len_grps - 1) // ckglobals.LINES_PER_PAGE + 1
		self.setTitle(f'{len_grps} {self.titel.replace(" Rezepte", "")} ({self.video_count} {"Video" if self.video_count == 1 else "Videos"})')
		self["label_green"].setText(f"Sortierung: {self.sortname[self.sort]}")
		self["pageinfo"].setText(f"Seite {int(self.curr_item // ckglobals.LINES_PER_PAGE + 1)} von {self.max_page}")
		kochentries, titellist, videolist, picurllist = [], [], [], []
		for index, group in enumerate(self.grps):
			ident = str(group.get("id", ""))
			titel = group.get("title", "")
			time = str(group.get("preparationTime", ""))
			if count := group.get("numVotes", ""):
				count = str(count)
				score = str(round(group.get("rating", "") / 5, 1) * 5).replace(".", "_").replace("_0", "")
			else:
				count = "keine"
				score = "0"
			preview_image_id = group.get("previewImageId", "")
			picurl = f'{ckglobals.PIC_BASEURL}{ident}/bilder/{preview_image_id}/crop-160x120/{titel.replace(" ", "-")}.jpg' if preview_image_id else ckglobals.NO_PIC_URL
			text = group.get("subtitle", "")
			if len(text) > 155:
				text = f"{text[:155]}…"
			titellist.append(titel)
			videolist.append(group.get("hasVideo", ""))
			picurllist.append(picurl)
			png = join(ckglobals.ICONS_PATH, f"small-{score}.png")
			kochentries.append((index, titel, loadPNG(png) if fileExists(png) else None, f"({count})", text, time))
		self.titellist = titellist
		self.videolist = videolist
		self.picurllist = picurllist
		self.kochentries = kochentries
		self.preview_page = -1
		self.len = len(kochentries)
		self["menu"].updateList(kochentries)
		self["menu"].setCurrentIndex(self.curr_item)
		self.curr_item = self["menu"].getCurrentIndex()
		self.set_prev_icons(self.curr_item - self.curr_item % ckglobals.LINES_PER_PAGE)

	def menu_selection_changed(self):
		if not self.len:
			return
		self.curr_item = min(self["menu"].getCurrentIndex(), self.len - 1)
		self["label_rezeptnr"].setText(f"Rezept Nr. {self.curr_item + 1}")
		self["pageinfo"].setText(f"Seite {self.curr_item // ckglobals.LINES_PER_PAGE + 1} von {self.max_page}")
		preview_page = self.curr_item // ckglobals.LINES_PER_PAGE
		if preview_page != self.preview_page:
			self.preview_page = preview_page
			self.set_prev_icons(preview_page * ckglobals.LINES_PER_PAGE)

	def show_rlist(self):
		for index in range(ckglobals.LINES_PER_PAGE):
			self[f"pic{index}"].hide()
			self[f"vid{index}"].hide()
		self["label_red"].setText(ckglobals.TO_FAVORITES)
		self["label_green"].setText("")
		self["label_yellow"].setText("Suche")
		self["label_rezeptnr"].setText(f"Rezept Nr. {self.curr_item + 1}")
		self["label_ok"].setText("zum Rezept")
		self["button_ok"].show()
		self["menu"].show()
		self["menu"].updateList(self.kochentries)
		self["menu"].setCurrentIndex(min(self.curr_item, max(len(self.kochentries) - 1, 0)))

	def ok(self):
		self.curr_item = self["menu"].getCurrentIndex()
		if self.grps:
			self.open_recipe(self.curr_item)

	def red(self):
		if self.grps:
			self.curr_item = self["menu"].getCurrentIndex()
			name = self.titellist[self.curr_item]
			self.session.openWithCallback(self.red_return, MessageBox, f"\nRezept '{name}' zu den Favoriten hinzufügen?", MessageBox.TYPE_YESNO, timeout=10, default=True)

	def red_return(self, answer):
		if answer is True:
			self.curr_item = self["menu"].getCurrentIndex()
			self.add_favorite(self.titellist[self.curr_item], self.grps[self.curr_item].get("id", ""))
			self.session.open(CKFavoriten)

	def green(self):
		if self.sortname:
			self.sort = (self.sort + 1) % len(self.sortname)
			self.curr_item = 0
			callInThread(self.fill_rlist)

	def yellow(self):
		self.curr_item = self["menu"].getCurrentIndex()
		self.session.open(CKFavoriten, False)

	def next_page(self):
		self.curr_item = self["menu"].getCurrentIndex()
		offset = self.curr_item % ckglobals.LINES_PER_PAGE
		if self.curr_item + ckglobals.LINES_PER_PAGE > self.len - 1 and offset > (self.len - 1) % ckglobals.LINES_PER_PAGE:
			self.curr_item = self.len - 1
			self["menu"].setCurrentIndex(self.curr_item)
			self.set_prev_icons(self.curr_item - offset)
		elif self.curr_item + ckglobals.LINES_PER_PAGE > self.len - 1:
			self.curr_item = offset
			self["menu"].setCurrentIndex(self.curr_item)
			self.set_prev_icons(0)
		else:
			self.curr_item += ckglobals.LINES_PER_PAGE
			self["menu"].setCurrentIndex(self.curr_item)
			self.set_prev_icons(self.curr_item - offset)
		self["label_rezeptnr"].setText(f"Rezept Nr. {self.curr_item + 1}")
		self["pageinfo"].setText(f"Seite {int(self.curr_item // ckglobals.LINES_PER_PAGE + 1)} von {self.max_page}")

	def prev_page(self):
		self.curr_item = self["menu"].getCurrentIndex()
		offset = self.curr_item % ckglobals.LINES_PER_PAGE
		lasttop = (self.len - 1) // ckglobals.LINES_PER_PAGE * ckglobals.LINES_PER_PAGE
		if self.curr_item - ckglobals.LINES_PER_PAGE < 0 and offset > (self.len - 1) % ckglobals.LINES_PER_PAGE:
			self.curr_item = self.len - 1
			self["menu"].setCurrentIndex(self.curr_item)
			self.set_prev_icons(lasttop)
		elif self.curr_item - ckglobals.LINES_PER_PAGE < 0:
			self.curr_item = lasttop + offset
			self["menu"].setCurrentIndex(self.curr_item)
			self.set_prev_icons(lasttop)
		else:
			self.curr_item -= ckglobals.LINES_PER_PAGE
			self["menu"].setCurrentIndex(self.curr_item)
			self.set_prev_icons(self.curr_item - offset)
		self["label_rezeptnr"].setText(f"Rezept Nr. {self.curr_item + 1}")
		self["pageinfo"].setText(f"Seite {int(self.curr_item // ckglobals.LINES_PER_PAGE + 1)} von {self.max_page}")

	def goto_page(self, number):
		self.session.openWithCallback(self.number_entered, CKGetNumber, number, 0)

	def number_entered(self, number):
		if number:
			count = min(int(number), self.max_page)
			if count != int(number):
				self.session.open(MessageBox, f"\nNur {count} Seiten verfügbar. Gehe zu Seite {count}.", MessageBox.TYPE_INFO, timeout=2, close_on_any_key=True)
			self.curr_item = (count - 1) * ckglobals.LINES_PER_PAGE
			self["menu"].setCurrentIndex(self.curr_item)
			self.set_prev_icons(self.curr_item)
			self["label_rezeptnr"].setText(f"Rezept Nr. {self.curr_item + 1}")
			self["pageinfo"].setText(f"Seite {self.curr_item // ckglobals.LINES_PER_PAGE + 1} von {self.max_page}")

	def eject(self, answer):
		self.exit()

	def exit(self):
		self.close()

	def play_video(self):
		if self.grps:
			self.curr_item = self["menu"].getCurrentIndex()
			callInThread(self.load_recipe_video, self.grps[self.curr_item].get("id", ""))

	def load_recipe_video(self, ident):
		rezept = self.get_rez(ident)
		if rezept and (video_id := rezept.get("recipeVideoId", "")):
			self.play_recipe_video(video_id)

	def play_recipe_video(self, video_id):
		result, errmsg = self.get_api_data(apiurl=f"videos/{video_id}")
		if errmsg:
			self.show_api_error(errmsg)
		callFromThread(self.open_video_result, result)

	def show_api_error(self, errmsg):
		self.session.openWithCallback(self.eject, MessageBox, f"\nFehlermeldung vom Chefkoch.de Server: {errmsg}", MessageBox.TYPE_INFO, timeout=30, close_on_any_key=True)

	def get_grps(self):  # hole die gewünschte Rezeptgruppe (alle Rezepte, davon 'videocount' mit Video)
		limit = config.plugins.chefkoch.maxrecipes.value
		videocount, grps = 0, []
		for index in range(max((limit) // 100, 1)):
			result, errmsg = self.get_api_data(apiurl="recipes", params={"query": self.query, "offset": index * 100, "limit": min(limit, 100)})  # 3= sort by 'rating'
			if errmsg:
				callFromThread(self.show_api_error, errmsg)
				callFromThread(self.close)
				return []
			for entry in result.get("results", []):
				recipe = entry.get("recipe", {})
				if recipe.get("isRejected", ""):
					continue
				grp = {}
				grp["id"] = recipe.get("id", "")
				grp["createdAt"] = recipe.get("createdAt", "")
				grp["preparationTime"] = recipe.get("preparationTime", "")
				if rating := recipe.get("rating", ""):
					grp["rating"] = rating.get("rating", "")
					grp["numVotes"] = rating.get("numVotes", "")
				else:
					grp["rating"] = 0
					grp["numVotes"] = False
				if recipe.get("hasImage", ""):
					grp["previewImageId"] = recipe.get("previewImageId", "")
				else:
					grp["previewImageId"] = False
				grp["hasVideo"] = recipe.get("hasVideo", "")
				titel = str(recipe.get("title", ""))
				grp["title"] = titel
				grp["subtitle"] = str(recipe.get("subtitle", ""))
				if recipe.get("hasVideo", ""):
					videocount += 1
				grps.append(grp)
		self.video_count = videocount
		if self.sort == 0:
			return grps
		elif self.sort == 1:
			return sorted(grps, key=itemgetter("numVotes"), reverse=True)
		elif self.sort == 2:
			return sorted(grps, key=itemgetter("rating"), reverse=True)
		elif self.sort == 3:
			return sorted(grps, key=itemgetter("hasVideo", "numVotes"), reverse=True)
		elif self.sort == 4:
			return sorted(grps, key=itemgetter("createdAt"), reverse=True)
		else:
			return []

	def set_prev_icons(self, toppos):
		self.preview_generation += 1
		generation = self.preview_generation
		for index in range(ckglobals.LINES_PER_PAGE):
			if len(self.picurllist) > toppos + index:
				callInThread(self.pic_download, self.picurllist[toppos + index], index, generation)
				if self.videolist[toppos + index]:
					self[f"vid{index}"].show()
				else:
					self[f"vid{index}"].hide()
			else:
				self[f"pic{index}"].hide()
				self[f"vid{index}"].hide()

	def get_rez(self, ident):  # hole den jeweiligen Rezeptdatensatz
		result, errmsg = self.get_api_data(apiurl=f"recipes/{ident}")
		if errmsg:
			callFromThread(self.show_api_error, errmsg)
		return result


class CKDetailView(AllScreen):
	skin = """
		<screen name="CKDetailView" position="center,center" size="1280,720" resolution="1280,720" title="lade Daten, bitte warten..." flags="wfNoBorder" backgroundColor="background">
			<widget source="Title" render="Label" position="center,0" size="870,60" font="Regular; 24" transparent="1" foregroundColor="#336f3d" backgroundColor="white" halign="center" valign="center" zPosition="3" />
			<eLabel position="0,0" size="1280,62" backgroundColor="#00FFFFFF,#00EEF6EF,#00DCEBDC,vertical" zPosition="0" />
			<eLabel position="0,60" size="1280,2" backgroundColor="#003B8047" zPosition="1" />
			<ePixmap position="0,0" size="80,60" pixmap="{iconspath}/chefkoch.png" scaleFlags="scale" alphatest="blend" zPosition="1" />
			<eLabel position="0,0" size="1280,720" backgroundColor="#35101E13,#45101A12,#35080F09,vertical" zPosition="-10" transparent="0" />
			<widget render="Label" source="global.CurrentTime" position="1112,0" size="120,30" font="Regular;26" foregroundColor="#697279" backgroundColor="white" halign="center" valign="center" zPosition="2">
				<convert type="ClockToText">Format:%H:%M:%S</convert>
			</widget>
			<widget source="release" render="Label" position="42,20" size="45,20" font="Regular; 14" foregroundColor="#697279" backgroundColor="white" halign="left" valign="center" transparent="1" zPosition="2" />
			<widget name="picture" position="center,70" size="280,210" scaleFlags="centerScaled" zPosition="1" />
			<widget name="postvid" position="center,144" size="50,50" pixmap="{iconspath}/videoicon.png" scaleFlags="scale" alphatest="blend" zPosition="1" />
			<widget name="starsbg" position="52,74" size="228,40" pixmap="{iconspath}/starsbar_empty.png" scaleFlags="scale" transparent="1" zPosition="0" alphatest="blend" />
			<widget name="stars" position="52,74" size="228,40" pixmap="{iconspath}/starsbar_filled.png" scaleFlags="scale" transparent="1" />
			<widget source="scoretext" render="Label" position="52,130" size="440,130" font="Regular; 20" halign="left" zPosition="1" transparent="1" />
			<widget source="recipetext" render="Label" position="790,70" size="438,190" font="Regular; 20" halign="left" zPosition="1" transparent="1" />
			<widget name="textpage" position="50,300" size="1178,374" font="Regular;{fontsize}" scrollbarMode="showOnDemand" scrollbarBorderWidth="2" scrollbarWidth="10" scrollbarForegroundColor="#b5d7bb" scrollbarBorderColor="#336F3D" halign="left" zPosition="0" transparent="1" />
			<widget source="label_1-0" render="Label" position="86,254" size="350,26" font="Regular; 20" foregroundColor="white" backgroundColor="background" halign="left" transparent="1" zPosition="1" />
			<widget name="button_1-0" position="48,252" size="30,30" pixmap="{iconspath}/1-0.png" scaleFlags="scale" alphatest="blend" zPosition="1" />
			<widget name="button_play" position="794,252" size="30,30" pixmap="{iconspath}/play.png" scaleFlags="scale" alphatest="blend" zPosition="1" />
			<widget source="label_play" render="Label" position="832,254" size="240,24" font="Regular;18" foregroundColor="white" backgroundColor="background" halign="left" transparent="1" zPosition="2" />
			<widget source="button_red" render="Label" position="4,686" size="8,30" backgroundColor="#00821c17,#00fe0000,vertical" zPosition="2" />
			<widget source="label_red" render="Label" position="24,690" size="180,24" font="Regular;18" foregroundColor="white" backgroundColor="background" halign="left" transparent="1" zPosition="2" />
			<widget source="button_green" render="Label" position="214,686" size="8,30" backgroundColor="#00006600,#0024a424,vertical" zPosition="2" />
			<widget source="label_green" render="Label" position="234,690" size="300,24" font="Regular;18" foregroundColor="white" backgroundColor="background" halign="left" transparent="1" zPosition="2" />
			<widget source="button_yellow" render="Label" position="544,686" size="8,30" backgroundColor="#007a6213,#00e6c619,vertical" zPosition="2" />
			<widget source="label_yellow" render="Label" position="564,690" size="240,24" font="Regular;18" foregroundColor="white" backgroundColor="background" halign="left" transparent="1" zPosition="2" />
			<widget name="button_ok" position="992,686" size="30,30" pixmap="{iconspath}/ok.png" scaleFlags="scale" alphatest="blend" zPosition="1" />
			<widget source="label_ok" render="Label" position="1030,690" size="180,24" font="Regular;18" foregroundColor="white" backgroundColor="background" halign="left" transparent="1" zPosition="2" />
			<eLabel position="0,680" size="1280,1" backgroundColor="#3B8047" zPosition="5" />
			<widget source="Line_Bottom" render="Label" position="50,290" size="1178,1" backgroundColor="#3B8047" zPosition="0" />
		</screen>"""

	def __init__(self, session, ident, titel, score=None, count=0):  # score und count sind nur fallbacks
		self.score = self.to_float_or_zero(score)
		self.count = count
		scale = {"HD": 1.0, "FHD": 1.5, "WQHD": 3.0}.get(ckglobals.RESOLUTION, 1.5)
		fontsize = str(int((18 if config.plugins.chefkoch.bigfontsize.value else 16) * scale))
		self.skin = self.skin.replace(ckglobals.PLACE_HOLDER, ckglobals.ICONS_PATH).replace("{fontsize}", fontsize)
		Screen.__init__(self, session, self.skin)
		self.session = session
		self.curr_id = ident
		self.titel = titel
		self.rezept = f"{ckglobals.WEB_BASEURL}/rezepte/"
		self.comment = False
		self.pic_count, self.kom_len, self.img_len = 0, 0, 0
		self.rez, self.kom, self.img = {}, {}, {}
		self.image_generation = 0
		self.pic_file = ""
		for name in ("picture", "postvid", "starsbg", "button_1-0", "button_ok", "button_play"):
			self[name] = Pixmap()
		self["stars"] = ProgressBar()
		self["textpage"] = ScrollLabel("")
		for name in ("scoretext", "recipetext", "label_1-0", "label_ok", "label_play", "Line_Bottom"):
			self[name] = StaticText()
		for name in ("button_red", "button_green", "button_yellow"):
			self[name] = StaticText(" ")
		self["label_red"] = StaticText(ckglobals.TO_FAVORITES)
		self["label_green"] = StaticText("Rezept per Email")
		self["label_yellow"] = StaticText()
		self["release"] = StaticText(ckglobals.RELEASE)
		self["NumberActions"] = NumberActionMap(
			["NumberActions", "OkCancelActions", "ColorActions", "ChannelSelectBaseActions", "ButtonSetupActions"],
			{
				"ok": self.ok,
				"cancel": self.exit,
				"play": self.play_video,
				"playpause": self.play_video,
				"nextBouquet": self["textpage"].pageDown,
				"prevBouquet": self["textpage"].pageUp,
				"red": self.red,
				"yellow": self.yellow,
				"green": self.green,
				"0": self.goto_page,
				"1": self.goto_page,
				"2": self.goto_page,
				"3": self.goto_page,
				"4": self.goto_page,
				"5": self.goto_page,
				"6": self.goto_page,
				"7": self.goto_page,
				"8": self.goto_page,
				"9": self.goto_page,
			},
			-1,
		)
		self["actions"] = ActionMap(
			["DirectionActions"],
			{
				"up": self["textpage"].pageUp,
				"down": self["textpage"].pageDown,
				"left": self["textpage"].pageUp,
				"right": self["textpage"].pageDown,
			},
			-1,
		)
		self.onLayoutFinish.append(self.on_layout_finished)

	def on_layout_finished(self):
		self["picture"].hide()
		self["postvid"].hide()
		self["starsbg"].hide()
		self["stars"].hide()
		self["button_1-0"].hide()
		self["button_ok"].hide()
		self["button_play"].hide()
		self["Line_Bottom"].setText("")
		callInThread(self.fill_recipe)

	def format_datum(self, date):
		return str(datetime.strptime(date[:10], "%Y-%m-%d").strftime("%d.%m.%Y"))

	def format_datum_zeit(self, date):
		datum = datetime.strptime(date[:10], "%Y-%m-%d").strftime("%d.%m.%Y")
		zeit = datetime.strptime(date[11:19], "%H:%M:%S").strftime("%H:%M")
		return f"vom {datum} um {zeit}"

	def format_username(self, username, rank, trim):
		trim = trim if trim > 0 else 100
		return "Unbekannt" if "unknown" in username else f"{username} ({rank}*)"

	def fill_recipe(self):  # fülle das Rezept
		rez = self.rez = self.get_rez(self.curr_id)
		if not rez:
			return
		plaintitel = self.titel.replace("'", "")
		picurl = f'{ckglobals.PIC_BASEURL}{self.curr_id}/bilder/{rez.get("previewImageId", "")}/crop-960x720/{plaintitel}.jpg' if rez.get("hasImage", "") else ckglobals.NO_PIC_URL
		self.image_generation += 1
		self.pic_download(picurl, generation=self.image_generation)
		if ratings := rez.get("rating", {}):
			rating = ratings.get("rating", 0)
			num_votes = ratings.get("numVotes", "keine")
			scoretext = f'{rating:1.1f} ({num_votes} Bewertungen)'
			score = rating * 20.0
		else:
			scoretext = ckglobals.NO_RATING
			score = 0.0
		preptime = rez.get("preparationTime", "")
		cooktime = rez.get("cookingTime", "")
		resttime = rez.get("restingTime", "")
		totaltime = rez.get("totalTime", "")
		self.pic_count = rez.get("imageCount", "")
		if preptime != 0:
			scoretext += f"\nArbeitszeit\t: {self.get_time_string(preptime)}"
		if cooktime != 0:
			scoretext += f"\nKoch-/Backzeit\t: {self.get_time_string(cooktime)}"
		if resttime != 0:
			scoretext += f"\nRuhezeit\t: {self.get_time_string(resttime)}"
		if totaltime != 0:
			scoretext += f"\nGesamtzeit\t: {self.get_time_string(totaltime)}"
		effort = ("keiner", "simpel", "normal", "pfiffig")
		recipetext = f"Rezept-Identnr.\t: {self.curr_id}"
		recipetext += f'\nAufwand\t: {effort[rez.get("difficulty", "")]}'
		recipetext += f'\nErstellername\t: {self.format_username(rez.get("owner", "").get("username", ""), rez.get("owner", "").get("rank", ""), 22)}'
		recipetext += f'\nErstelldatum\t: {self.format_datum(rez.get("createdAt", ""))}'
		if nutrition := rez.get("nutrition", ""):
			kcalori = nutrition.get("kCalories", "")
			kcalori = f"{kcalori}" if kcalori else "k.A."
			protein = nutrition.get("proteinContent", "")
			protein = f"{protein} g" if protein else "k.A."
			fatcont = nutrition.get("fatContent", "")
			fatcont = f"{fatcont} g" if fatcont else "k.A."
			carbohyd = nutrition.get("carbohydrateContent", "")
			carbohyd = f"{carbohyd} g" if carbohyd else "k.A."
			recipetext += f"\n\n{'kcal':13}{'Eiweiß':13}{'Fett':14}{'Kohlenhydr.':14}"
			recipetext += f"\n{kcalori:13}{protein:13}{protein:12}{carbohyd}"
		self.img = self.get_img(self.curr_id)
		self.kom = self.get_kom(self.curr_id)
		callFromThread(self.apply_recipe_result, rez, score, scoretext, recipetext)

	def apply_recipe_result(self, rez, score, scoretext, recipetext):
		self.setTitle(str(rez.get("title", "")))
		self["stars"].setValue(score)
		self["stars"].show()
		self["starsbg"].show()
		self["scoretext"].setText(scoretext)
		self["recipetext"].setText(str(recipetext))
		self["Line_Bottom"].setText(" ")
		if self.pic_count == 1:
			self["label_ok"].setText("Vollbild")
			self["button_ok"].show()
		elif self.pic_count > 1:
			self["label_ok"].setText(f"{self.img_len} Rezeptbilder")
			self["button_ok"].show()
		else:
			self["label_ok"].setText("")
			self["button_ok"].hide()
		self.show_rezept()

	def show_api_error(self, errmsg):
		self.session.openWithCallback(self.eject, MessageBox, f"\nFehlermeldung vom Chefkoch.de Server: {errmsg}", MessageBox.TYPE_INFO, timeout=30, close_on_any_key=True)

	def get_rez(self, ident):  # hole den jeweiligen Rezeptdatensatz
		result, errmsg = self.get_api_data(apiurl=f"recipes/{ident}")
		if errmsg:
			callFromThread(self.show_api_error, errmsg)
		if self.score and self.count:  # bei einigen Rezeptdetails fehlen die Bewertungen
			if not result.get("rating"):
				result["rating"] = {}
			if not result["rating"].get("rating"):
				result["rating"]["rating"] = self.score
			if not result["rating"].get("numVotes"):
				result["rating"]["numVotes"] = self.count
		return result

	def get_img(self, ident):  # hole die jeweilige Rezeptbilderliste
		result, errmsg = self.get_api_data(apiurl=f"recipes/{ident}/images", params={"offset": 0, "limit": config.plugins.chefkoch.maxpictures.value})
		img = {}
		if errmsg:
			callFromThread(self.show_api_error, errmsg)
		else:
			count = result.get("count", 0)
			self.img_len = min(int(config.plugins.chefkoch.maxpictures.value), count)
			img["count"] = self.img_len
			img["results"] = result.get("results", "")
		return img

	def get_kom(self, ident):  # hole die jeweilige Rezeptkommentarliste
		maxcomments = config.plugins.chefkoch.maxcomments.value
		result, errmsg = self.get_api_data(apiurl=f"recipes/{ident}/comments", params={"offset": 0, "limit": maxcomments})
		if errmsg:
			callFromThread(self.show_api_error, errmsg)
		else:
			self.kom_len = min(maxcomments, result.get("count", 0))
		return result

	def get_time_string(self, duration):
		days = duration // 1440
		hours = duration // 60
		minutes = duration % 60
		if days == 0:
			daytext = ""
			hourtext = f"ca. {hours} h" if hours != 0 else ""
			minutetext = f"{minutes} min" if minutes != 0 else ""
		else:
			daytext = f"{days} Tage" if days > 1 else "1 Tag"
			hourtext = ""
			minutetext = ""
		ausgabe = f"{daytext} {hourtext} {minutetext}"
		return ausgabe

	def ok(self):
		if self.rez and self.pic_count == 1:
			self.session.openWithCallback(self.show_pic, CKFullScreen, self.pic_file)
		elif self.rez and self.pic_count > 1:
			self.session.open(CKPicShow, self.titel, self.rez, self.img)

	def red(self):
		if self.rez:
			name = self.rez.get("title", self.titel)
			self.session.openWithCallback(self.red_return, MessageBox, f"\nRezept '{name}' zu den Favoriten hinzufügen?", MessageBox.TYPE_YESNO, timeout=10, default=True)

	def red_return(self, answer):
		if answer is True and self.rez:
			self.add_favorite(self.rez.get("title", self.titel), self.curr_id)
			self.session.open(CKFavoriten)

	def green(self):
		if self.rez and config.plugins.chefkoch.mail.value:
			mailto = [(index.strip(),) for index in config.plugins.chefkoch.mailto.value.split(",")]
			self.session.openWithCallback(self.green_return, ChoiceBox, title="Rezept an folgende E-Mail Adresse senden:", list=mailto)
		elif self.rez:
			self.session.open(MessageBox, "\nDie E-Mail Funktion ist nicht aktiviert. Aktivieren Sie die E-Mail Funktion im Setup des Plugins.", MessageBox.TYPE_INFO, timeout=5, close_on_any_key=True)

	def goto_page(self, number):
		if number == 0:
			self["textpage"].lastPage()
		elif number == 1 and self.comment:
			self.show_comments()
		elif number == 1:
			self.show_rezept()

	def yellow(self):
		if self.kom_len > 0 and self.comment:
			self.comment = False
			self.show_rezept()
		elif self.kom_len > 0:
			self.comment = True
			self.show_comments()

	def show_comments(self):
		self["label_yellow"].setText("Beschreibung einblenden")
		self["label_1-0"].setText("Erster/Letzer Kommentar")
		self["button_1-0"].show()
		if self.pic_count == 1:
			self["label_ok"].setText("Vollbild")
			self["button_ok"].show()
		elif self.pic_count > 1:
			self["label_ok"].setText(f"{self.img_len} Rezeptbilder")
			self["button_ok"].show()
		else:
			self["label_ok"].setText("")
			self["button_ok"].hide()
		self["textpage"].setText("")
		callInThread(self.fill_comments)

	def show_rezept(self):
		self["label_green"].setText("Rezept per Email")
		self["label_1-0"].setText("")
		self["button_1-0"].hide()
		if self.kom_len > 0:
			self["label_yellow"].setText(f"{self.kom_len} Kommentare einblenden")
		else:
			self["label_yellow"].setText("")
		if self.pic_count == 1:
			self["label_ok"].setText("Vollbild")
			self["button_ok"].show()
		elif self.pic_count > 1:
			self["label_ok"].setText(f"{self.img_len} Rezeptbilder")
			self["button_ok"].show()
		else:
			self["label_ok"].setText("")
			self["button_ok"].hide()
		self["textpage"].setText("")
		if self.rez and self.rez.get("hasVideo", ""):
			self["postvid"].show()
			self["label_play"].setText("Video abspielen")
			self["button_play"].show()
		else:
			self["postvid"].hide()
			self["label_play"].setText("")
			self["button_play"].hide()
		callInThread(self.fill_rezept)

	def eject(self, answer):
		self.exit()

	def exit(self):
		self.close()

	def play_video(self):
		if video_id := self.rez.get("recipeVideoId", ""):
			callInThread(self.play_recipe_video, video_id)

	def play_recipe_video(self, video_id):
		result, errmsg = self.get_api_data(apiurl=f"videos/{video_id}")
		if errmsg:
			callFromThread(self.show_api_error, errmsg)
			return
		callFromThread(self.open_video_result, result)

	def green_return(self, answer):
		if answer:
			self.send_rezept(answer[0])

	def send_rezept(self, mail_to):
		effort = ["keine", "simpel", "normal", "pfiffig"]
		msg_text = f'<p>Linkadresse: <a href="{self.rezept}{self.curr_id}">{self.rezept}{self.curr_id}</a></p>'
		rez = self.rez
		rating = rez.get("rating", {})
		scoretext = f'{rating.get("rating", ""):1.1f} ({rating.get("numVotes", "")} Bewertungen)' if rez and rez.get("rating", "") else ckglobals.NO_RATING
		preptime = rez.get("preparationTime", "") if rez else ""
		cooktime = rez.get("cookingTime", "") if rez else ""
		resttime = rez.get("restingTime", "") if rez else ""
		totaltime = rez.get("totalTime", "") if rez else ""
		if preptime != 0:
			scoretext += f"\nArbeitszeit   : {self.get_time_string(preptime)}"
		if cooktime != 0:
			scoretext += f"\nKoch-/Backzeit: {self.get_time_string(cooktime)}"
		if resttime != 0:
			scoretext += f"\nRuhezeit      : {self.get_time_string(resttime)}"
		if totaltime != 0:
			scoretext += f"\nGesamtzeit    : {self.get_time_string(totaltime)}"
		msg_text += scoretext
		recipetext = f"\n\nRezept-Identnr.: {self.curr_id}"
		recipetext += f'\nAufwand: {effort[rez.get("difficulty", "")] if rez else ""}'
		recipetext += f'\nErstellername : {self.format_username(rez.get("owner", "").get("username", ""), rez.get("owner", "").get("rank", ""), 22) if rez else ""}'
		recipetext += f'\nErstelldatum: {self.format_datum(rez.get("createdAt", "")) if rez else ""}'
		if rez and (nutrition := rez.get("nutrition", "")):
			kcalori = nutrition.get("kCalories", "")
			kcalori = str(kcalori) if kcalori else "k.A."
			protein = nutrition.get("proteinContent", "")
			protein = f"{protein}g" if protein else "k.A."
			fatcont = nutrition.get("fatContent", "")
			fatcont = f"{fatcont}g" if fatcont else "k.A."
			carbohyd = nutrition.get("carbohydrateContent", "")
			carbohyd = f"{carbohyd}g" if carbohyd else "k.A."
			recipetext += "\n\nkcal  Eiweiß  Fett  Kohlenhydr."
			recipetext += f"\n{kcalori} {protein} {fatcont} {carbohyd}"
		msg_text += f"{recipetext}\n\n"
		if subtitle := rez.get("subtitle", "") if rez else "":
			msg_text += f"BESCHREIBUNG: {subtitle}\n\n"
		msg_text += "ZUTATEN\n"
		for i in range(len(rez.get("ingredientGroups", "")) if rez else 0):
			for j in range(len(rez.get("ingredientGroups", "")[i].get("ingredients", "")) if rez else 0):
				if not (i == 0 and j == 0):
					msg_text += "; "
				if rez and rez.get("ingredientGroups", "")[i].get("ingredients", "")[j].get("amount", "") != 0:
					msg_text += f'{str(rez.get("ingredientGroups", "")[i].get("ingredients", "")[j].get("amount", "")).replace(".0", "")} '
					msg_text += f'{rez.get("ingredientGroups", "")[i].get("ingredients", "")[j].get("unit", "")} '
				msg_text += rez.get("ingredientGroups", "")[i].get("ingredients", "")[j].get("name", "") if rez else ""
				msg_text += rez.get("ingredientGroups", "")[i].get("ingredients", "")[j].get("usageInfo", "") if rez else ""
		msg_text += f'\n\nZUBEREITUNG\n{rez.get("instructions", "")}' if rez else ""
		msg_text += "\n" + str("_" * 30) + "\nChefkoch.de"
		email_picture = getattr(self, "pic_file", "")
		email_picture_ready = False
		if fileExists(ckglobals.EMAIL_PIC_FILE):
			try:
				remove(ckglobals.EMAIL_PIC_FILE)
			except OSError as error:
				self.ck_log(f"Vorherige E-Mail-Grafik konnte nicht entfernt werden: {error}")
		if email_picture and fileExists(email_picture):
			try:
				with Image.open(email_picture) as image:
					image.resize((320, 240), Image.Resampling.LANCZOS).save(ckglobals.EMAIL_PIC_FILE)
				email_picture_ready = True
			except (OSError, ValueError) as error:
				self.ck_log(f"E-Mail-Grafik konnte nicht vorbereitet werden: {error}")
		mail_from = config.plugins.chefkoch.mailfrom.value
		mail_login = config.plugins.chefkoch.login.value
		mail_password = config.plugins.chefkoch.password.value
		mail_server = config.plugins.chefkoch.server.value
		mail_port = config.plugins.chefkoch.port.value
		msg_root = MIMEMultipart("related")
		msg_root["Subject"] = f"Chefkoch.de: {self.titel}"
		msg_root["From"] = mail_from
		msg_root["To"] = mail_to  # bei Bedarf ergänzbar: msg_root['Cc'] =cc
		msg_root.preamble = "Multi-part message in MIME format."
		msg_alternative = MIMEMultipart("alternative")
		msg_root.attach(msg_alternative)
		msg_alternative.attach(MIMEText(msg_text, _subtype="plain", _charset="UTF-8"))
		msg_header = f'"{self.titel}" gesendet vom Plugin "Chefkoch.de"'
		msg_text = msg_text.replace("\n", "<br>")
		image_html = '<img src="cid:0"><br>' if email_picture_ready else ""
		msg_alternative.attach(MIMEText(f"<b>{msg_header}</b><br><br>{image_html}{msg_text}", "html"))
		if email_picture_ready:
			with open(ckglobals.EMAIL_PIC_FILE, "rb") as img:
				msg_image = MIMEImage(img.read(), _subtype="jpeg")
			msg_image.add_header("Content-ID", "<0>")
			msg_root.attach(msg_image)
		if self.send_email(mail_server, mail_login, mail_password, msg_root, config.plugins.chefkoch.starttls.value, mail_port):
			self.ck_log(f"Email sent successfully to {mail_to}.")
			self.session.open(MessageBox, f"E-Mail an {mail_to} erfolgreich gesendet.", MessageBox.TYPE_INFO, timeout=5, close_on_any_key=True)
		else:
			self.ck_log(f"The email to {mail_to} could not be sent.")
			self.session.open(MessageBox, f"E-Mail an {mail_to} konnte nicht versendet werden.", MessageBox.TYPE_INFO, timeout=5, close_on_any_key=True)

	def send_email(self, mail_server, username, password, message, starttls=True, mail_port=None):
		tls_context = create_default_context()
		try:
			if starttls:  # STARTTLS, typically port 587
				with SMTP(mail_server, mail_port or 587, timeout=30) as server:
					server.ehlo()
					server.starttls(context=tls_context)
					server.ehlo()
					server.login(username, password)
					server.send_message(message)
			else:  # implicit SSL/TLS, typically port 465
				with SMTP_SSL(mail_server, mail_port or 465, context=tls_context, timeout=30) as server:
					server.ehlo()
					server.login(username, password)
					server.send_message(message)
			return True
		except SMTPAuthenticationError as error:
			self.ck_log(f"SMTP login failed: {error}")
			self.session.open(MessageBox, f"E-Mail konnte aufgrund eines Serverproblems oder fehlerhafter\nAnmeldedaten (Login oder Passwort) nicht gesendet werden!\nERROR: {error}", MessageBox.TYPE_ERROR, timeout=10, close_on_any_key=True)
		except SMTPConnectError as error:
			self.ck_log(f"Connection to the SMTP server failed: {error}")
			self.session.open(MessageBox, f"Verbindung zum SMTP-Server fehlgeschlagen: {error}", MessageBox.TYPE_ERROR, timeout=10, close_on_any_key=True)
		except SMTPException as error:
			self.ck_log(f"SMTP error: {error}")
			self.session.open(MessageBox, f"SMTP-Fehler: {error}", MessageBox.TYPE_ERROR, timeout=10, close_on_any_key=True)
		except OSError as error:
			self.ck_log(f"Network or TLS error: {error}")
			self.session.open(MessageBox, f"Netzwerk- oder TLS-Fehler: {error}", MessageBox.TYPE_ERROR, timeout=10, close_on_any_key=True)
		return False

	def get_repeat_counts(self):  # ermittle die korrekte Anzahl Wiederholungen für korrekte Stringausgabe der Trennlinie
		counters = {"HD": (96, 105), "FHD": (102, 109), "WQHD": (106, 111)}.get(ckglobals.RESOLUTION, (102, 109))
		return counters[0] if config.plugins.chefkoch.bigfontsize.value else counters[1]

	def fill_comments(self):  # fülle die Kommentaransicht
		text = ""
		for idx, kom in enumerate(self.kom.get("results", "")):
			text += f"Kommentar {idx + 1}/{self.kom_len} von "
			text += self.format_username(kom.get("owner", "").get("username", ""), kom.get("owner", "").get("rank", ""), 0)
			text += f' {self.format_datum_zeit(kom.get("createdAt", ""))} Uhr\n'
			text += kom.get("text", "")
			text += f'\n{"_" * self.get_repeat_counts()}\n'
		text += "\nChefkoch.de"
		callFromThread(self["textpage"].setText, text)

	def fill_rezept(self):  # fülle die Rezeptansicht
		text = ""
		rez = self.rez
		if rez and rez.get("subtitle", ""):
			text += f'BESCHREIBUNG: {rez.get("subtitle", "")}\n\n'
		text += "ZUTATEN\n"
		for i in range(len(rez.get("ingredientGroups", "")) if rez else 0):
			for j in range(len(rez.get("ingredientGroups", "")[i].get("ingredients", "")) if rez else 0):
				if not (i == 0 and j == 0):
					text += "; "
				if rez and rez.get("ingredientGroups", "")[i].get("ingredients", "")[j].get("amount", "") != 0:
					text += f'{str(rez.get("ingredientGroups", "")[i].get("ingredients", "")[j].get("amount", "")).replace(".0", "")} '
					text += f'{rez.get("ingredientGroups", "")[i].get("ingredients", "")[j].get("unit", "")} '
				text += rez.get("ingredientGroups", "")[i].get("ingredients", "")[j].get("name", "") if rez else ""
				text += rez.get("ingredientGroups", "")[i].get("ingredients", "")[j].get("usageInfo", "") if rez else ""
		text += f'\n\nZUBEREITUNG\n{rez.get("instructions", "")}' if rez else ""
		text += f'\n{"_" * self.get_repeat_counts()}\nChefkoch.de'
		callFromThread(self.show_recipe_text, str(text))

	def show_recipe_text(self, text):
		self["textpage"].setText(text)
		self["picture"].show()


class CKGetNumber(AllScreen):
	skin = """
	<screen name="CKGetNumber" position="center,center" size="174,70" resolution="1280,720" backgroundColor="black00" flags="wfNoBorder" title=" ">
		<widget source="number" render="Label" position="0,0" size="174,70" font="Regular;40" halign="center" valign="center" transparent="1" zPosition="1" />
	</screen>"""

	def __init__(self, session, number, max_pics):
		Screen.__init__(self, session, self.skin)
		self.field = str(number)
		self.max_pics = max_pics
		self["number"] = StaticText(self.field)
		self["actions"] = NumberActionMap(
			["SetupActions"],
			{
				"cancel": self.quit,
				"ok": self.key_ok,
				"1": self.key_number,
				"2": self.key_number,
				"3": self.key_number,
				"4": self.key_number,
				"5": self.key_number,
				"6": self.key_number,
				"7": self.key_number,
				"8": self.key_number,
				"9": self.key_number,
				"0": self.key_number,
			},
			-1,
		)
		self.t_imer = eTimer()
		self.t_imer.callback.append(self.key_ok)
		self.t_imer.start(2500, True)

	def key_number(self, number):
		self.t_imer.start(2000, True)
		self.field = f"{self.field}{number}"
		self["number"].setText(self.field)
		if len(self.field) >= 3:
			self.key_ok()

	def key_ok(self):
		self.t_imer.stop()
		self.close(int(self.field))

	def quit(self):
		self.t_imer.stop()
		self.close(0)


class CKPicShow(AllScreen):
	skin = """
		<screen name="CKPicShow" position="center,center" size="1280,720" resolution="1280,720" title="" flags="wfNoBorder" backgroundColor="background">
			<widget source="Title" render="Label" position="center,12" size="1000,32" font="Regular; 24" transparent="1" foregroundColor="#336f3d" backgroundColor="white" halign="center" valign="center" zPosition="3" />
			<eLabel position="0,0" size="1280,62" backgroundColor="#00FFFFFF,#00EEF6EF,#00DCEBDC,vertical" zPosition="0" />
			<eLabel position="0,60" size="1280,2" backgroundColor="#003B8047" zPosition="1" />
			<ePixmap position="0,0" size="80,60" pixmap="{iconspath}/chefkoch.png" scaleFlags="scale" alphatest="blend" zPosition="1" />
			<eLabel position="0,0" size="1280,720" backgroundColor="#35101E13,#45101A12,#35080F09,vertical" zPosition="-10" transparent="0" />
			<widget source="release" render="Label" position="42,20" size="45,20" font="Regular; 14" foregroundColor="#697279" backgroundColor="white" halign="left" valign="center" transparent="1" zPosition="2" />
			<widget source="scoretext" render="Label" position="14,130" size="260,50" font="Regular;20" foregroundColor="white" backgroundColor="background" halign="left" zPosition="1" transparent="1" />
			<widget name="picture" position="270,70" size="720,540" scaleFlags="centerScaled" alphatest="blend" zPosition="1" />
			<widget source="picindex" render="Label" position="1000,70" size="250,260" foregroundColor="white" backgroundColor="background" font="Regular;22" halign="left" zPosition="1" transparent="1" />
			<widget source="pictext" render="Label" position="30,614" size="1220,48" font="Regular;22" foregroundColor="white" backgroundColor="background" halign="center" valign="center" zPosition="1" transparent="1" />
			<eLabel name="Line_Bottom" position="0,674" size="1280,1" backgroundColor="#3B8047" zPosition="3" />
			<widget source="label_left-right" render="Label" position="664,688" size="240,24" font="Regular;18" foregroundColor="white" backgroundColor="background" halign="left" transparent="1" zPosition="2" />
			<widget name="button_left-right" position="624,684" size="30,30" pixmap="{iconspath}/left-right.png" scaleFlags="scale" alphatest="blend" zPosition="1" />
			<widget source="label_ok" render="Label" position="364,688" size="240,24" font="Regular;18" foregroundColor="white" backgroundColor="background" halign="left" transparent="1" zPosition="2" />
			<widget name="button_ok" position="324,684" size="30,30" pixmap="{iconspath}/ok.png" scaleFlags="scale" alphatest="blend" zPosition="1" />
			<widget name="starsbg" position="14,74" size="228,40" pixmap="{iconspath}/starsbar_empty.png" scaleFlags="scale" transparent="1" zPosition="0" alphatest="blend" />
			<widget name="stars" position="14,74" size="228,40" pixmap="{iconspath}/starsbar_filled.png" scaleFlags="scale" transparent="1" />
		</screen>"""

	def __init__(self, session, titel, recipe, images):
		self.skin = self.skin.replace(ckglobals.PLACE_HOLDER, ckglobals.ICONS_PATH)
		Screen.__init__(self, session, self.skin)
		self.session = session
		self.rez = recipe
		self.img = images
		self.titel = titel
		self.curr_id = str(recipe["id"])
		self.setTitle(titel)
		self.pixlist = []
		self.max_pics = 0
		self.pic_index = 0
		self.image_generation = 0
		self.pic_file = ""
		self["stars"] = ProgressBar()
		for name in ("starsbg", "picture", "button_ok", "button_left-right"):
			self[name] = Pixmap()
		self["stars"].hide()
		self["starsbg"].hide()
		self["picture"].show()
		for name in ("scoretext", "picindex", "pictext", "label_ok", "label_left-right"):
			self[name] = StaticText()
		self["release"] = StaticText(ckglobals.RELEASE)
		self["NumberActions"] = NumberActionMap(
			["NumberActions", "OkCancelActions", "DirectionActions", "ColorActions", "HelpActions"],
			{
				"ok": self.ok,
				"cancel": self.exit,
				"right": self.picup,
				"left": self.picdown,
				"up": self.picup,
				"down": self.picdown,
				"0": self.goto_pic,
				"1": self.goto_pic,
				"2": self.goto_pic,
				"3": self.goto_pic,
				"4": self.goto_pic,
				"5": self.goto_pic,
				"6": self.goto_pic,
				"7": self.goto_pic,
				"8": self.goto_pic,
				"9": self.goto_pic,
			},
			-1,
		)
		self.onLayoutFinish.append(self.on_layout_finished)

	def on_layout_finished(self):
		rez = self.rez
		self["label_ok"].setText("Vollbild")
		self["button_ok"].show()
		self["label_left-right"].setText("Zurück / Vorwärts")
		self["button_left-right"].show()
		self.setTitle(str(self.titel))
		if subtitle := rez.get("subtitle", ""):
			self["pictext"].setText(f"BESCHREIBUNG: {subtitle}")
		if rating := rez.get("rating", ""):
			score = rating.get("rating", "") * 20
			scoretext = f'{rating.get("rating", "")} ({rating.get("numVotes", "")} Bewertungen)'
		else:
			score = 0.0
			scoretext = ckglobals.NO_RATING
		self["starsbg"].show()
		self["stars"].show()
		self["stars"].setValue(score)
		self["scoretext"].setText(scoretext)
		if self.img.get("count", 0) > 0:
			self.pixlist.extend(image.get("id", "") for image in self.img.get("results", []))
			picurl = f'{ckglobals.PIC_BASEURL}{self.curr_id}/bilder/{rez.get("previewImageId", "")}/crop-960x720/{self.titel}.jpg'
			self.image_generation += 1
			callInThread(self.pic_download, picurl, None, self.image_generation)
			self.max_pics = len(self.pixlist) - 1
			self.update_pic_index()
		else:
			self.session.open(MessageBox, "\nKein Foto vorhanden", MessageBox.TYPE_INFO, timeout=2, close_on_any_key=True)

	def format_username(self, username, rank, trim=100):
		return "Unbekannt" if "unknown" in username else f"{username} ({rank})"

	def ok(self):
		self.session.openWithCallback(self.show_pic, CKFullScreen, self.pic_file)

	def picup(self):
		self.pic_index += 1 if self.pic_index < self.max_pics else - self.pic_index
		self.load_current_pic()

	def picdown(self):
		self.pic_index -= 1 if self.pic_index > 0 else - self.max_pics
		self.load_current_pic()

	def goto_pic(self, number):
		self.session.openWithCallback(self.number_entered, CKGetNumber, number, self.max_pics)

	def number_entered(self, number):
		if number > self.max_pics + 1:
			number = self.max_pics + 1
		self.pic_index = number - 1
		self.load_current_pic()

	def current_image(self):
		results = self.img.get("results") or []
		return results[self.pic_index] if 0 <= self.pic_index < len(results) else {}

	def update_pic_index(self):
		owner = self.current_image().get("owner", {})
		username = self.format_username(owner.get("username", ""), owner.get("rank", ""), 22)
		self["picindex"].setText(f"Bild {self.pic_index + 1} von {self.max_pics + 1}\nvon {username}")

	def load_current_pic(self):
		picurl = f'{ckglobals.PIC_BASEURL}{self.curr_id}/bilder/{self.current_image().get("id", "")}/crop-960x720/{self.titel}.jpg' if self.rez.get("hasImage", "") else ckglobals.NO_PIC_URL
		self.image_generation += 1
		callInThread(self.pic_download, picurl, None, self.image_generation)
		self.update_pic_index()

	def exit(self):
		self.close()


class CKFullScreen(AllScreen):
	skin = """
		<screen name="CKFullScreen" position="center,center" size="1280,720" resolution="1280,720" flags="wfNoBorder" title="" >
			<eLabel position="0,0" size="1280,720" backgroundColor="#35101E13,#45101A12,#35080F09,vertical" zPosition="-10" transparent="0" />
			<eLabel position="center,center" size="960,720" backgroundColor="black" zPosition="1" />
			<widget name="picture" position="center,center" size="960,720" scaleFlags="centerScaled" alphatest="blend" zPosition="2" />
		</screen>"""

	def __init__(self, session, pic_file):
		self.skin = self.skin.replace(ckglobals.PLACE_HOLDER, ckglobals.ICONS_PATH)
		Screen.__init__(self, session, self.skin)
		self.session = session
		self.pic_file = pic_file
		self["picture"] = Pixmap()
		self["picture"].show()
		self["actions"] = ActionMap(
			["OkCancelActions"],
			{
				"ok": self.exit,
				"cancel": self.exit,
			},
			-1,
		)
		self.onLayoutFinish.append(self.on_layout_finished)

	def on_layout_finished(self):
		self.show_pic()

	def exit(self):
		self.close()


class CKFavoriten(AllScreen):
	skin = """
		<screen name="CKFavoriten" position="344,10" size="590,700" resolution="1280,720" title="" flags="wfNoBorder" backgroundColor="background">
			<widget source="Title" render="Label" position="40,14" size="510,32" font="Regular; 24" transparent="1" foregroundColor="#336f3d" backgroundColor="white" halign="center" valign="center" zPosition="3" />
			<eLabel position="0,0" size="590,62" backgroundColor="#00FFFFFF,#00EEF6EF,#00DCEBDC,vertical" zPosition="0" />
			<eLabel position="0,60" size="590,2" backgroundColor="#003B8047" zPosition="1" />
			<ePixmap position="0,0" size="80,60" pixmap="{iconspath}/chefkoch.png" scaleFlags="scale" alphatest="blend" zPosition="1" />
			<eLabel position="0,0" size="590,700" backgroundColor="#35101E13,#45101A12,#35080F09,vertical" zPosition="-10" transparent="0" />
			<widget source="release" render="Label" position="42,20" size="45,20" font="Regular; 14" foregroundColor="#697279" backgroundColor="white" halign="left" valign="center" transparent="1" zPosition="2" />
			<widget source="favmenu" render="Listbox" position="10,74" size="570,580" itemCornerRadiusSelected="5" itemGradientSelected="#00285532,#00458C51,#00285532,vertical" enableWrapAround="1" foregroundColor="white" foregroundColorSelected="white"
				backgroundColor="background" scrollbarMode="showOnDemand" zPosition="1" transparent="1">
				<convert type="TemplatedMultiContent">{"template": [
					MultiContentEntryText(pos=(4,0), size=(562,34), font=0, flags=RT_HALIGN_CENTER|RT_VALIGN_CENTER|RT_ELLIPSIS, textBWidth=1, textBColor="#00152E19", text=0)
					],
					"fonts": [gFont("Regular",22)],
					"itemHeight":34
					}
				</convert>
			</widget>
			<widget source="label_red" render="Label" position="40,668" size="120,24" font="Regular;18" halign="left" transparent="1" zPosition="2" />
			<widget source="button_red" render="Label" position="14,664" size="8,30" backgroundColor="#00821c17,#00fe0000,vertical" zPosition="2" />
			<eLabel name="Line_Top" position="8,72" size="572,1" backgroundColor="#3B8047" zPosition="3" />
			<eLabel name="Line_Left" position="8,72" size="1,582" backgroundColor="#3B8047" zPosition="3" />
			<eLabel name="Line_Right" position="580,72" size="1,582" backgroundColor="#3B8047" zPosition="3" />
			<eLabel name="Line_Bottom" position="8,654" size="572,1" backgroundColor="#3B8047" zPosition="3" />
		</screen>"""

	def __init__(self, session, favmode=True):
		self.skin = self.skin.replace(ckglobals.PLACE_HOLDER, ckglobals.ICONS_PATH)
		Screen.__init__(self, session, self.skin)
		self["release"] = StaticText(ckglobals.RELEASE)
		self.favmode = favmode
		self.session = session
		self.favlist = []
		self.fav_id = []
		self.faventries = []
		self["favmenu"] = List()
		self["button_red"] = StaticText(" ")
		self["label_red"] = StaticText("Entferne Favorit" if self.favmode else "Entferne Suchbegriff")
		self["actions"] = ActionMap(
			["OkCancelActions", "ColorActions", "NumberActions"],
			{
				"ok": self.ok,
				"cancel": self.exit,
				"red": self.red,
				"0": self.move2end,
				"1": self.move2first,
			},
			-1,
		)
		self.onLayoutFinish.append(self.make_fav)

	def make_fav(self):
		if self.favmode:
			self.setTitle("Chefkoch - Favoriten")
			self.favoriten = ckglobals.FAVORITES
		else:
			self.setTitle("Chefkoch - letzte Suchbegriffe")
			self.favoriten = ckglobals.SEARCHES
			titel = ckglobals.NEW_SEARCH
			self.faventries.append((titel,))
			self.favlist.append(titel)
			self.fav_id.append("")
		for titel, ident in self.read_favorites():
			self.faventries.append((titel,))
			self.favlist.append(titel)
			self.fav_id.append(ident)
		self["favmenu"].updateList(self.faventries)

	def read_favorites(self):
		records = []
		with FAVORITE_LOCK:
			if fileExists(self.favoriten):
				try:
					with open(self.favoriten, encoding="utf-8") as f:
						for line in f:
							title, separator, ident = line.rstrip("\n").partition(":::")
							if separator:
								records.append((title, ident))
				except OSError as error:
					self.ck_log(f"Favoriten konnten nicht gelesen werden: {error}")
		return records

	def write_favorites(self, records):
		new_file = f"{self.favoriten}.new"
		with FAVORITE_LOCK:
			try:
				with open(new_file, "w", encoding="utf-8") as f:
					f.writelines(f"{title}:::{ident}\n" for title, ident in records)
				replace(new_file, self.favoriten)
			except OSError as error:
				self.ck_log(f"Favoriten konnten nicht geschrieben werden: {error}")
				if fileExists(new_file):
					remove(new_file)

	def reload_favorites(self):
		self.favlist = []
		self.fav_id = []
		self.faventries = []
		self.make_fav()

	def ok(self):
		self.curr_item = self.get_index(self["favmenu"])
		if len(self.favlist) > 0:
			titel = self.favlist[self.curr_item]
			if self.favmode:
				self.session.open(CKDetailView, self.fav_id[self.curr_item], titel)
			elif titel == ckglobals.NEW_SEARCH:
				titel = ""
				self.session.openWithCallback(self.search_return, VirtualKeyBoard, title="Chefkoch - Suche Rezepte:", text=titel)
			else:
				self.session.open(CKOverview, titel, f'mit "{titel}" gefundene Rezepte', 0)

	def search_return(self, search):
		if search and search != "":
			with FAVORITE_LOCK:
				records = self.read_favorites()
				if not any(ident == search for _, ident in records):
					records.append((search, search))
					self.write_favorites(records)
			self.session.openWithCallback(self.exit, CKOverview, search, f'mit "{search}" gefundene Rezepte', 0)

	def red(self):
		if len(self.favlist) > 0:
			try:
				self.curr_item = self.get_index(self["favmenu"])
				name = self.favlist[self.curr_item]
			except IndexError:
				name = ""
			if name not in (ckglobals.NEW_SEARCH, "") and self.favmode:
				text = f'\nRezept "{name}" aus den Favoriten entfernen?'
				self.session.openWithCallback(self.red_return, MessageBox, text, MessageBox.TYPE_YESNO, timeout=10, default=False)
			elif name not in (ckglobals.NEW_SEARCH, ""):
				text = f'\nsuche "{name}" aus den letzten Suchbegriffen entfernen?'
				self.session.openWithCallback(self.red_return, MessageBox, text, MessageBox.TYPE_YESNO, timeout=10, default=False)

	def red_return(self, answer):
		if answer is True:
			self.curr_item = self.get_index(self["favmenu"])
			try:
				favorite = self.fav_id[self.curr_item]
			except IndexError:
				favorite = "NONE"
			with FAVORITE_LOCK:
				records = [(title, ident) for title, ident in self.read_favorites() if ident != favorite]
				self.write_favorites(records)
			self.reload_favorites()

	def move2first(self):
		self.curr_item = self.get_index(self["favmenu"])
		selected = (self.favlist[self.curr_item], self.fav_id[self.curr_item])
		with FAVORITE_LOCK:
			records = self.read_favorites()
			if selected in records:
				records.remove(selected)
				records.insert(0, selected)
				self.write_favorites(records)
		self.reload_favorites()

	def move2end(self):
		self.curr_item = self.get_index(self["favmenu"])
		selected = (self.favlist[self.curr_item], self.fav_id[self.curr_item])
		with FAVORITE_LOCK:
			records = self.read_favorites()
			if selected in records:
				records.remove(selected)
				records.append(selected)
				self.write_favorites(records)
		self.reload_favorites()

	def get_index(self, list):
		return list.getCurrentIndex()

	def exit(self):
		self.close()


class CKMain(AllScreen):
	skin = """
		<screen name="CKMain" position="344,10" size="590,700" resolution="1280,720" title="kontaktiere den Server..." flags="wfNoBorder" backgroundColor="background">
			<eLabel position="0,0" size="590,700" backgroundColor="#35101E13,#45101A12,#35080F09,vertical" zPosition="-10" transparent="0" />
			<widget source="Title" render="Label" position="60,14" size="490,32" font="Regular; 24" transparent="1" foregroundColor="#336f3d" backgroundColor="white" halign="center" valign="center" zPosition="3" />
			<eLabel position="0,0" size="590,62" backgroundColor="#00FFFFFF,#00F4F8F4,#00E7F1E8,vertical" zPosition="0" />
			<eLabel position="0,60" size="590,2" backgroundColor="#003B8047" zPosition="1" />
			<ePixmap position="0,0" size="80,60" pixmap="{iconspath}/chefkoch.png" scaleFlags="scale" alphatest="blend" zPosition="1" />
			<widget source="release" render="Label" position="42,20" size="45,20" font="Regular; 14" foregroundColor="#697279" backgroundColor="white" halign="left" valign="center" transparent="1" zPosition="2" />
			<widget source="totalrecipes" render="Label" position="460,42" size="120,16" font="Regular; 14" foregroundColor="#697279" backgroundColor="white" halign="right" transparent="1" zPosition="2" />
			<widget source="menulist" render="Listbox" position="10,70" size="570,576" itemCornerRadiusSelected="5" itemGradientSelected="#00285532,#00458C51,#00285532,vertical" enableWrapAround="1" scrollbarMode="showOnDemand" scrollbarBorderWidth="2" scrollbarWidth="10"
				scrollbarForegroundColor="#b5d7bb" scrollbarBorderColor="#336F3D" foregroundColor="white" foregroundColorSelected="white" backgroundColor="background" zPosition="2" transparent="1">
				<convert type="TemplatedMultiContent">{"template": [
					MultiContentEntryText(pos=(4,0), size=(562,34), font=0, flags=RT_HALIGN_CENTER|RT_VALIGN_CENTER|RT_ELLIPSIS, textBWidth=1, textBColor="#00152E19", text=0)
					],
					"fonts": [gFont("Regular",22)],
					"itemHeight":36
					}
				</convert>
			</widget>
			<eLabel position="12,632" size="566,20" font="Regular; 14" text="*** Authors: Kashmir(†), Mr.Servo, jbleyel - skinned by stein17 ***" foregroundColor="grey" backgroundColor="background" halign="center" valign="center" transparent="1" zPosition="4" />
			<widget source="button_red" render="Label" position="14,664" size="8,30" backgroundColor="#00821c17,#00fe0000,vertical" transparent="0" zPosition="2" />
			<widget source="label_red" render="Label" position="30,668" size="90,24" font="Regular;18" halign="left" transparent="1" zPosition="2" />
			<widget source="button_green" render="Label" position="124,664" size="8,30" backgroundColor="#00006600,#0024a424,vertical" transparent="0" zPosition="2" />
			<widget source="label_green" render="Label" position="140,668" size="90,24" font="Regular;18" halign="left" transparent="1" zPosition="2" />
			<widget source="button_yellow" render="Label" position="234,664" size="8,30" backgroundColor="#007a6213,#00e6c619,vertical" transparent="0" zPosition="2" />
			<widget source="label_yellow" render="Label" position="250,668" size="90,24" font="Regular;18" halign="left" transparent="1" zPosition="2" />
			<eLabel name="Rahmen_grün" position="514,668" size="60,24" backgroundColor="#3B8047" zPosition="1" />
			<eLabel name="Füllung" position="516,670" size="56,20" backgroundColor="#c1d2c7" zPosition="2" />
			<eLabel text="Menü" position="516,670" size="56,20" zPosition="5" font="Regular; 14" halign="center" valign="center" foregroundColor="black" backgroundColor="grey" transparent="1" />
			<eLabel name="Line_Left" position="8,72" size="1,582" backgroundColor="#3B8047" zPosition="3" />
			<eLabel name="Line_Right" position="580,72" size="1,582" backgroundColor="#3B8047" zPosition="3" />
			<eLabel name="Line_Top" position="8,72" size="572,1" backgroundColor="#3B8047" zPosition="3" />
			<eLabel name="Line_Bottom" position="8,654" size="572,1" backgroundColor="#3B8047" zPosition="3" />
		</screen>"""

	def __init__(self, session):
		self.session = session
		self.skin = self.skin.replace(ckglobals.PLACE_HOLDER, ckglobals.ICONS_PATH)
		Screen.__init__(self, session, self.skin)
		self.apidata = None
		self.main_id = None
		self.actmenu = "mainmenu"
		self["menulist"] = List()
		self.mainmenuindex = 0
		self.secondmenuindex = 0
		self["label_red"] = StaticText("Favorit")
		self["label_green"] = StaticText("Zufall")
		self["label_yellow"] = StaticText("Suche")
		for name in ("button_red", "button_green", "button_yellow"):
			self[name] = StaticText(" ")
		self["release"] = StaticText(ckglobals.RELEASE)
		self["totalrecipes"] = StaticText()
		self["actions"] = ActionMap(
			["OkCancelActions", "ColorActions", "ChannelSelectBaseActions", "InfoActions", "MenuActions"],
			{
				"ok": self.ok,
				"cancel": self.exit,
				"nextBouquet": self.zap,
				"prevBouquet": self.zap,
				"red": self.fav,
				"yellow": self.yellow,
				"green": self.zufall,
				"menu": self.config,
			},
			-1,
		)
		self.movie_stop = config.usage.on_movie_stop.value
		self.movie_eof = config.usage.on_movie_eof.value
		config.usage.on_movie_stop.value = "quit"
		config.usage.on_movie_eof.value = "quit"
		self.prepare_paths()
		self.onLayoutFinish.append(self.on_layout_finished)

	def on_layout_finished(self):
		callInThread(self.make_main_menu)

	def ok(self):
		self.curr_item = self["menulist"].getCurrentIndex()
		if self.actmenu == "mainmenu" and self.main_id:
			self.mainmenuindex = self.curr_item
			main_id = self.main_id[self.curr_item]
			if main_id == "998":  # Id für CK-Video Hauptmenü (= Secondmenu)
				self.ck_video = True
				callInThread(self.make_video_menu, main_id)
			elif main_id == "996":  # Id für CK-Magazin Hauptmenü (= Secondmenu)
				self.ck_video = False
				self.curr_kat = self.get_mkat()
				callInThread(self.make_second_menu, main_id)
			else:
				self.ck_video = False
				self.curr_kat = self.get_nkat()
				if list(filter(lambda index: index["parentId"] == main_id, self.curr_kat)):
					callInThread(self.make_second_menu, main_id)
				else:
					sort = 4 if main_id == "999" else 1  # Datumsortierung für "Das perfekte Dinner"
					query = f"{self.mainmenuquery[self.curr_item]}&orderBy=6"  # 6= sort by 'createdAt'
					self.session.openWithCallback(self.select_main_menu, CKOverview, query, f'"{self.mainmenutitle[self.curr_item]}"', sort)

		elif self.actmenu == "secondmenu":
			self.secondmenuindex = self.curr_item
			second_id = self.second_id[self.curr_item]
			if self.curr_kat and list(filter(lambda index: index["parentId"] == second_id, self.curr_kat)):
				callInThread(self.make_third_menu, second_id)
			else:
				sort = 3 if self.ck_video else 1  # Videosortierung für "Chefkoch Video"
				query = f"{self.secondmenuquery[self.curr_item]}&orderBy=3"  # 3= sort by 'rating'
				self.session.openWithCallback(self.select_second_menu, CKOverview, query, f'"{self.secondmenutitle[self.curr_item]}"', sort)

		elif self.actmenu == "thirdmenu":
			sort = 3 if self.ck_video else 1  # Videosortierung für "Chefkoch Video"
			query = f"{self.thirdmenuquery[self.curr_item]}&orderBy=3"  # 3= sort by 'rating'
			self.session.openWithCallback(self.select_third_menu, CKOverview, query, f'"{self.thirdmenutitle[self.curr_item]}"', sort)

	def make_video_menu(self, parent_id):
		self.curr_kat = self.get_vkat()
		if self.curr_kat:
			self.make_second_menu(parent_id)

	def make_main_menu(self):
		result, errmsg = self.get_api_data(apiurl="recipes", params={"limit": 1})
		if errmsg:
			callFromThread(self.show_api_error, errmsg)
			callFromThread(self.close)
			return
		self.nkat = []  # Normalkategorien
		self.vkat = []  # Videokategorien
		self.mkat = []  # Magazinkategorien
		self.mainmenulist = []
		self.mainmenuquery = []
		self.mainmenutitle = []
		self.main_id = []
		self.curr_kat = self.get_nkat()
		for index in range(len(self.curr_kat)):
			if self.curr_kat[index]["level"] == 1:
				self.mainmenulist.append((str(self.curr_kat[index]["descriptionText"]),))
				self.mainmenuquery.append(self.curr_kat[index]["descriptionText"])
				self.mainmenutitle.append(self.curr_kat[index]["descriptionText"])
				self.main_id.append(self.curr_kat[index]["id"])
		callFromThread(self.apply_main_menu, result)

	def apply_main_menu(self, result):
		self.setTitle("Hauptmenü")
		self["totalrecipes"].setText(f'{result.get("count", "")} Rezepte')
		self["menulist"].updateList(self.mainmenulist)
		self.select_main_menu()

	def make_second_menu(self, parent_id):
		self.secondmenulist = []
		self.secondmenuquery = []
		self.secondmenutitle = []
		self.second_id = []
		self.parent_id = parent_id
		if self.curr_kat:
			for index in range(len(self.curr_kat)):
				if self.curr_kat[index]["level"] == 2 and self.curr_kat[index]["parentId"] == parent_id:
					self.secondmenulist.append((str(self.curr_kat[index]["descriptionText"]),))
					self.secondmenuquery.append(self.curr_kat[index]["descriptionText"])
					self.secondmenutitle.append(self.curr_kat[index]["descriptionText"])
					self.second_id.append(self.curr_kat[index]["id"])
			self.secondmenuindex = 0
			title = ""
			for currkat in self.curr_kat:
				if currkat["id"] == parent_id:
					title = currkat["title"]
					break
			callFromThread(self.apply_second_menu, title)

	def apply_second_menu(self, title):
		if title:
			self.setTitle(title)
		self.select_second_menu()

	def make_third_menu(self, parent_id):
		self.thirdmenulist = []
		self.thirdmenuquery = []
		self.thirdmenutitle = []
		if self.curr_kat:
			for currkat in self.curr_kat:
				if currkat["level"] == 3 and currkat["parentId"] == parent_id:
					self.thirdmenulist.append((currkat["descriptionText"],))
					self.thirdmenuquery.append(currkat["descriptionText"])
					self.thirdmenutitle.append(currkat["descriptionText"])
			title = ""
			for currkat in self.curr_kat:
				if currkat["id"] == parent_id:
					title = currkat["title"]
					break
			callFromThread(self.apply_third_menu, title)

	def apply_third_menu(self, title):
		if title:
			self.setTitle(title)
		self["menulist"].updateList(self.thirdmenulist)
		self["menulist"].setCurrentIndex(0)
		self.select_third_menu()

	def show_api_error(self, errmsg):
		self.session.openWithCallback(self.eject, MessageBox, f"\nFehlermeldung vom Chefkoch.de Server: {errmsg}", MessageBox.TYPE_INFO, timeout=30, close_on_any_key=True)

	def make_vkat_db(self):  # hole alle verfügbaren Videokategorien
		result, errmsg = self.get_api_data(apiurl="videos", params={"offset": 0, "limit": 10000})
		if errmsg:
			callFromThread(self.show_api_error, errmsg)
			callFromThread(self.close)
			return False
		seen_formats = []
		with open(ckglobals.VKAT_DB, "a", encoding="utf-8") as f:
			for index in range(len(result)):
				data = result[index].get("video_format", "")
				format_id = "".join(x for x in data if x.isdigit())
				if data != "unknown" and format_id not in seen_formats:
					seen_formats.append(format_id)
					f.write(f"{data}|{data}\n")
		return True

	def get_nkat(self):  # erzeuge die normale Kategorie
		if not self.nkat:
			result, errmsg = self.get_api_data(apiurl="recipes/categories")
			if errmsg:
				callFromThread(self.show_api_error, errmsg)
				callFromThread(self.close)
				return []
			self.nkat = list(result)
			self.nkat.extend([  # "Chefkoch Magazin" ist nicht mehr per einfachem API-call verfügbar
#				{"id": "996", "title": "Chefkoch Magazin", "parentId": None, "level": 1, "descriptionText": "Chefkoch Magazin", "linkName": f"{ckglobals.WEB_BASEURL}/magazin/"},
				{"id": "998", "title": "Chefkoch Videos", "parentId": None, "level": 1, "descriptionText": "Chefkoch Videos", "linkName": f"{ckglobals.WEB_BASEURL}/video.html"},
				{"id": "999", "title": "Perfekte Dinner", "parentId": None, "level": 1, "descriptionText": "Das perfekte Dinner Rezepte", "linkName": f"{ckglobals.WEB_BASEURL}/das-perfekte-dinner.html"},
			])
		return self.nkat

	def get_vkat(self):  # erzeuge die Videokategorie
		if not self.vkat:
			if not fileExists(ckglobals.VKAT_DB) and not self.make_vkat_db():
				return []
			self.vkat.extend(item for item in self.nkat if item.get("level") == 1)
			index = 1000  # erzeuge eigene Video-IDs über 1000
			with open(ckglobals.VKAT_DB, encoding="utf-8") as f:
				for data in f:
					vdict = {}
					vdict["id"] = str(index)
					vdict["title"] = data.split("|")[1].replace("\n", "")
					if data.split("|")[0].startswith("drupal"):
						vdict["parentId"] = "998"  # Id für CK-Video Hauptmenü (= Secondmenu)
						vdict["level"] = 2
					else:
						vdict["parentId"] = "997"  # Id für CK-Video Untermenü (= Thirdmenu)
						vdict["level"] = 3
					vdict["descriptionText"] = data.split("|")[1].replace("\n", "")
					vdict["linkName"] = data.split("|")[0]
					self.vkat.append(vdict)
					index += 1
			self.vkat.append({"id": "997", "title": "weitere Videos", "parentId": "998", "level": 2, "descriptionText": ">>> weitere Chefkoch Videos <<<", "linkName": ""})
		return self.vkat

	def get_mkat(self):  # erzeuge die Magazinkategorie
		if not self.mkat:
			result, errmsg = self.get_api_data(apiurl="magazine/categories")
			if errmsg:
				callFromThread(self.show_api_error, errmsg)
				callFromThread(self.close)
				return
			offset = 2000  # erzeuge eigene Magazin-IDs über 2000
			root_entries = []
			for index in range(len(result)):
				mdict = {}
				entry = result[index]
				if entry.get("parent", "") == "34" and entry.get("published", ""):  # Id 34 ist die Root von CK-Magazin
					mdict["id"] = str(int(entry.get("id", "")) + offset)
					mdict["title"] = entry.get("name", "")
					mdict["parentId"] = "996"  # Id für CK-Magazin Hauptmenü (= Secondmenu)
					mdict["level"] = 2
					mdict["descriptionText"] = entry.get("name", "")
					mdict["linkName"] = entry.get("url", "")
					root_entries.append(mdict)
			self.mkat.extend(root_entries)
			child_entries = []
			for index in range(len(result)):
				for j in range(len(self.mkat)):
					mdict = {}
					parent_id = result[index].get("parent", "")
					if parent_id and int(parent_id) + offset == int(self.mkat[j]["id"]):
						mdict["id"] = str(int(result[index].get("id", "")) + offset)
						mdict["title"] = result[index].get("name", "")
						mdict["parentId"] = str(int(parent_id) + offset)
						mdict["level"] = 3
						mdict["descriptionText"] = result[index].get("name", "")
						mdict["linkName"] = result[index].get("url", "")
						child_entries.append(mdict)
						break
			self.mkat.extend(child_entries)
			self.mkat.reverse()
			self.mkat.append({"id": "996", "title": "Chefkoch Magazin", "parentId": None, "level": 1, "descriptionText": "Chefkoch Magazin", "linkName": f"{ckglobals.WEB_BASEURL}/magazin/"})
		return self.mkat

	def select_main_menu(self):
		self.actmenu = "mainmenu"
		self["menulist"].updateList(self.mainmenulist)
		self["menulist"].setCurrentIndex(self.mainmenuindex)

	def select_second_menu(self):
		if len(self.secondmenulist) > 0:
			self.actmenu = "secondmenu"
			self["menulist"].updateList(self.secondmenulist)
			self["menulist"].setCurrentIndex(self.secondmenuindex)

	def select_third_menu(self):
		if len(self.thirdmenulist) > 0:
			self.actmenu = "thirdmenu"
			self["menulist"].updateList(self.thirdmenulist)
			self["menulist"].setCurrentIndex(0)

	def yellow(self):
		self.session.open(CKFavoriten, False)

	def fav(self):
		self.session.open(CKFavoriten)

	def zufall(self):
		callInThread(self.load_random_recipe)

	def load_random_recipe(self):
		recipes = []
		limit = config.plugins.chefkoch.maxrecipes.value
		for offset in range(0, limit, 100):
			result, errmsg = self.get_api_data(
				apiurl="recipes",
				params={"query": "recipe-of-today", "offset": offset, "limit": min(limit - offset, 100)}
			)
			if errmsg:
				callFromThread(self.show_random_error, errmsg)
				return
			recipes.extend(
				entry.get("recipe", {})
				for entry in result.get("results", [])
				if not entry.get("recipe", {}).get("isRejected", False)
			)
		if not recipes:
			callFromThread(self.show_no_random_recipe)
			return
		recipe = choice(recipes)
		callFromThread(self.open_random_recipe, recipe)

	def open_random_recipe(self, recipe):
		self.session.open(CKDetailView, recipe.get("id", ""), recipe.get("title", "Zufallsrezept"))

	def show_random_error(self, errmsg):
		self.session.open(MessageBox, f"\nFehlermeldung vom Chefkoch.de Server: {errmsg}", MessageBox.TYPE_INFO, timeout=30, close_on_any_key=True)

	def show_no_random_recipe(self):
		self.session.open(MessageBox, "\nKein Zufallsrezept gefunden.", MessageBox.TYPE_INFO, timeout=5, close_on_any_key=True)

	def zap(self):
		servicelist = self.session.instantiateDialog(ChannelSelection)
		self.session.execDialog(servicelist)

	def config(self):
		config.usage.on_movie_stop.value = self.movie_stop
		config.usage.on_movie_eof.value = self.movie_eof
		self.session.open(CKConfig)

	def eject(self, dummy):
		self.exit()

	def exit(self):
		if self.actmenu == "mainmenu":
			config.usage.on_movie_stop.value = self.movie_stop
			config.usage.on_movie_eof.value = self.movie_eof
			self.close()
		elif self.actmenu == "secondmenu":
			self.curr_kat = self.get_nkat()
			self.setTitle("Hauptmenü")
			self.select_main_menu()
		elif self.actmenu == "thirdmenu" and self.curr_kat:
			for currkat in self.curr_kat:
				if currkat["id"] == self.parent_id:
					self.setTitle(currkat["title"])
					break
			self.select_second_menu()
		elif self.actmenu == "thirdmenu":
			self.select_second_menu()


class CKConfig(AllScreen, Setup):
	def __init__(self, session):
		Setup.__init__(self, session, "CKConfig", plugin="Extensions/Chefkoch", PluginLanguageDomain="Chefkoch")
