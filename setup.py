from setuptools import setup #type: ignore

install_requires = [
    'flask',
    'simple-websocket',
    'gevent',
    'gunicorn',
    'wtforms',
    'flask-wtf',
    'flask-login>=0.6.3',
    'email-validator',
    'pydndc>=0.29.3',
]

setup(
    name='WebDnD',
    version='0.1dev',
    python_requires='>=3.14',
    packages=['WebDnD',],
    install_requires=install_requires,
)
