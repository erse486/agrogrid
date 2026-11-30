def classFactory(iface):
    from .plugin import AgroGridPlugin
    return AgroGridPlugin(iface)
