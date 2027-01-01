#
# Copyright © 2021-2027, David Priver <david@davidpriver.com>
#

import logging
import os
logging.basicConfig(level=logging.INFO,format=f'{os.getpid()}'+'[%(asctime)s][%(levelname)s] - %(funcName)s: %(message)s')
__all__ = ['logging']
