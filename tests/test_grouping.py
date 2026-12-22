import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from controller import Controller
import grouping as g


def row(name, project="", wd="", mode="bridge", networks=None, **tags):
    return dict(name=name, id=name+"-id", project=project, mode=mode, networks=networks or [],
                _group=g.metadata({g.PROJECT+".working_dir":wd, **tags}))


class Grouping(unittest.TestCase):
    def test_companions(self):
        apps = g.detect([row("photos-web","photos","/DATA/AppData/album/app"),
                         row("db","photos","/DATA/AppData/album/app"),
                         row("photos-cert","helper","/DATA/AppData/album/tls"),
                         row("photos-copy","unrelated","/DATA/AppData/other"),
                         row("other","other","/DATA/AppData/album/other")])
        self.assertEqual([a["autoGroup"] for a in apps],["photos","photos","photos","unrelated","other"])
        self.assertNotIn("/DATA",str(apps))
        self.assertEqual(apps[2]["project"],"helper")

    def test_labels_and_shared_namespaces(self):
        apps = g.detect([row("alpha","alpha"),row("unrelated",networks=["alpha_default"]),
                         row("alpha-sidecar",networks=["alpha_default"]),
                         row("child",mode="container:alpha"),
                         row("swarm",**{"com.docker.stack.namespace":"photos"}),
                         row("custom",**{"io.wayline.group":"album"}),
                         row("casa","alt","/var/lib/casaos/apps/stack/extra")])
        self.assertEqual([a["autoGroup"] for a in apps],["alpha","","alpha","alpha","photos","album","stack"])

    def test_manual_and_reset(self):
        folder=Path(self.enterContext(tempfile.TemporaryDirectory()))
        c=Controller(folder)
        apps=g.detect([row("alpha","project"),row("beta")])
        c.state.update(docker=True,apps=apps)
        def change(items):
            c.change("groups",dict(revision=c.instance+"-"+str(c.tunnel_revision),changes=items))
        with patch.object(c,"clear_inbound",side_effect=AssertionError):
            change([dict(id="beta-id",group="project")])
        self.assertFalse(c.file.exists())
        Controller(folder).groups.apply(apps)
        self.assertEqual([a["displayProject"] for a in apps],["project","project"])
        for op in [dict(id="gone",group="bad"),dict(id="beta-id",group="<b>"),dict(id="beta-id")]:
            with self.assertRaises(ValueError):
                change([op])
        change([dict(id="beta-id",group=None),dict(id="alpha-id",group="")])
        self.assertEqual([a["displayProject"] for a in c.state["apps"]],["",""])
