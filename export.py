import threading

import matplotlib
matplotlib.use('Agg')  # no display on the server
from matplotlib import pyplot as plot
import ezdxf
from ezdxf.addons.drawing import RenderContext, Frontend
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
from ezdxf.addons.drawing.properties import LayoutProperties
from ezdxf.addons.drawing.config import Configuration
import logging

logger = logging.getLogger(__name__)


# pyplot keeps global state: only one PDF is rendered at a time
_render_lock = threading.Lock()


def generate_pdf(input_dxf, output_pdf):
    with _render_lock:
        _generate_pdf(input_dxf, output_pdf)


def _generate_pdf(input_dxf, output_pdf):
    config = Configuration.defaults()
    fig = None
    try:
        doc = ezdxf.readfile(input_dxf)
        layout = doc.modelspace()
        fig: plot.Figure = plot.figure(frameon=False)
        ax: plot.Axes = fig.add_axes((0, 0, 1, 1))
        ax.margins(0, 0)
        ctx = RenderContext(doc)
        layout_properties = LayoutProperties.from_layout(layout)
        layout_properties.set_colors("#FFFFFF")

        Frontend(ctx, MatplotlibBackend(ax),
                 config=config.with_changes(
                     lineweight_scaling=1.5,
                     min_lineweight=0.2)).draw_layout(
                layout,
                finalize=True,
                layout_properties=layout_properties,
                )
        fig.savefig(
            output_pdf, dpi=72, facecolor=ax.get_facecolor()
        )
    except IOError:
        logger.exception("File system related error")
    finally:
        if fig is not None:
            plot.close(fig)
